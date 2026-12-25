"""
Task specifications for analyses of soundings.

Each parallel task collects the soundings of one instrument of a satellite over
a window of the analysis period. The combining task finds the points within a
radius of each, whose coverage it computes as of the observations of a coverage
analysis (see `coverage.tasks.compute_coverage`).

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree
from tatc.analysis import (
    collect_limb_soundings,
    collect_occultations,
    collect_reflections,
)
from tatc.catalog import get_transmitters
from tatc.constants import EARTH_MEAN_RADIUS
from tatc.schemas import LimbSounder, OccultationReceiver, Satellite

from .. import limits
from ..analysis.schemas import EventResponseOptions
from ..analysis.summary import Weighting
from ..analysis.tasks import combine_animation, tag, untag
from ..analysis.timeline import seconds_since
from ..analysis.value import ValueSettings, summarize_member_value, total_coverage
from ..coverage.schemas import SufficiencyOptions
from ..coverage.tasks import aggregate, compute_coverage
from ..utils.serialization import empty_frame, from_geojson, to_response_json
from ..worker import app
from .schemas import (
    LATITUDE_BAND,
    LOCAL_TIME_BINS,
    SoundingAnalysisResult,
    SoundingCounts,
    SoundingKind,
    Soundings,
    SoundingSource,
    SoundingSummary,
    SourceCounts,
)

# time before and after a window over which to also collect occultations, so
# that those that cross its ends are whole (they last minutes)
OCCULTATION_MARGIN = timedelta(minutes=20)

# decimals of the coordinates (degrees) of soundings
COORDINATE_DECIMALS = 4

# columns of soundings, in seconds since the start of the analysis period and in
# degrees (see `schemas.Soundings`)
SOUNDING_COLUMNS = [
    "source",
    "start",
    "time",
    "end",
    "longitude",
    "latitude",
    "transmitter",
    "rising",
]

OBSERVATION_COLUMNS = [
    "target_hash",
    "satellite",
    "instrument",
    "start",
    "epoch",
    "end",
    "geometry",
]


def collect_soundings(  # pylint: disable=too-many-arguments
    satellite: Satellite,
    index: int,
    start: datetime,
    end: datetime,
    window_start: datetime,
    window_end: datetime,
    reflection_step: timedelta,
) -> pd.DataFrame:
    """
    Collects the soundings of an instrument of a satellite over a window of the
    analysis period. The navigation satellites of its constellations have the
    orbits of the TAT-C catalog, idealized as of the start of the period.

    Args:
        satellite (tatc.schemas.Satellite): The satellite.
        index (int): The index of the instrument.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        window_start (datetime.datetime): The start of the window (of limb
            scans, a whole number of cycles after that of the period, and of
            reflections, of steps).
        window_end (datetime.datetime): The end of the window (exclusive).
        reflection_step (datetime.timedelta): The time step of reflections.

    Returns:
        pandas.DataFrame: The soundings, with their `start`, `time`, and `end`,
            `longitude` and `latitude`, `transmitter` (its name, or `None`),
            and whether they are `rising` (1, 0, or -1 if not an occultation).
    """
    instrument = satellite.instruments[index]
    if isinstance(instrument, LimbSounder):
        found = collect_limb_soundings(satellite, window_start, window_end, index)
    else:
        transmitters = get_transmitters(instrument.constellations, epoch=start)
        if isinstance(instrument, OccultationReceiver):
            found = collect_occultations(
                satellite,
                transmitters,
                max(start, window_start - OCCULTATION_MARGIN),
                min(end, window_end + OCCULTATION_MARGIN),
                index,
            )
            found = found[
                (found["time"] >= pd.Timestamp(window_start))
                & (found["time"] < pd.Timestamp(window_end))
            ]
        else:
            found = collect_reflections(
                satellite,
                transmitters,
                window_start,
                window_end,
                index,
                time_step=reflection_step,
            )
            found = found.assign(
                position=found.geometry,
                start=found["time"],
                end=found["time"] + reflection_step,
            )
    positions = found["position"].to_numpy()
    return pd.DataFrame(
        {
            **{column: found[column].to_numpy() for column in ("start", "time", "end")},
            "longitude": shapely.get_x(positions),
            "latitude": shapely.get_y(positions),
            "transmitter": found.get("transmitter"),
            "rising": found["is_rising"].astype(int) if "is_rising" in found else -1,
        },
        index=range(len(found)) if "transmitter" not in found else None,
    )


@app.task
def collect_soundings_task(  # pylint: disable=too-many-arguments
    satellite: str,
    index: int,
    source: int,
    start: str,
    end: str,
    window_start: str,
    window_end: str,
    reflection_step: float,
) -> dict:
    """
    Task to collect the soundings of an instrument of a satellite over a window
    of the analysis period (see `collect_soundings`).

    Args:
        satellite (str): JSON serialized :class:`tatc.schemas.Satellite` object.
        index (int): The index of the instrument.
        source (int): The index of the instrument among those analyzed.
        start (str): ISO 8601 serialized start of the analysis period.
        end (str): ISO 8601 serialized end of the analysis period.
        window_start (str): ISO 8601 serialized start of the window.
        window_end (str): ISO 8601 serialized end of the window.
        reflection_step (float): The time step (seconds) of reflections.

    Returns:
        dict: Tagged (`sounding`) lists of the values of each column of
            `SOUNDING_COLUMNS`, with transmitters by name.
    """
    epoch = datetime.fromisoformat(start)
    soundings = collect_soundings(
        Satellite.model_validate_json(satellite),
        index,
        epoch,
        datetime.fromisoformat(end),
        datetime.fromisoformat(window_start),
        datetime.fromisoformat(window_end),
        timedelta(seconds=reflection_step),
    )
    return tag(
        "sounding",
        {
            "source": [source] * len(soundings),
            **{
                column: seconds_since(soundings[column], epoch)
                for column in ("start", "time", "end")
            },
            **{
                column: soundings[column].round(COORDINATE_DECIMALS).tolist()
                for column in ("longitude", "latitude")
            },
            "transmitter": [
                None if pd.isna(name) else name for name in soundings["transmitter"]
            ],
            "rising": soundings["rising"].tolist(),
        },
    )


def _unit_vectors(longitude: np.ndarray, latitude: np.ndarray) -> np.ndarray:
    """
    Gets the unit vectors (as rows) of directions from the center of a sphere.
    """
    x, y = np.radians(longitude), np.radians(latitude)
    return np.column_stack([np.cos(y) * np.cos(x), np.cos(y) * np.sin(x), np.sin(y)])


def observe_points(
    points: gpd.GeoDataFrame,
    soundings: pd.DataFrame,
    sources: List[SoundingSource],
    radius: float,
    epoch: datetime,
) -> gpd.GeoDataFrame:
    """
    Gets the observations of points by soundings: of each point, the soundings
    within a radius of it.

    Args:
        points (geopandas.GeoDataFrame): The points (with a `point_id`).
        soundings (pandas.DataFrame): The soundings (see `SOUNDING_COLUMNS`).
        sources (List[SoundingSource]): The instruments of the soundings.
        radius (float): The great-circle distance (meters).
        epoch (datetime.datetime): The start of the analysis period.

    Raises:
        ValueError: if there are too many, which the endpoint cannot tell of
            points where soundings are more frequent than over the globe.

    Returns:
        geopandas.GeoDataFrame: The observations (see `OBSERVATION_COLUMNS`).
    """
    if soundings.empty or points.empty:
        return empty_frame(OBSERVATION_COLUMNS)
    tree = cKDTree(
        _unit_vectors(
            soundings["longitude"].to_numpy(), soundings["latitude"].to_numpy()
        )
    )
    chord = 2 * np.sin(radius / EARTH_MEAN_RADIUS / 2)
    places = _unit_vectors(points.geometry.x.to_numpy(), points.geometry.y.to_numpy())
    # (counted before they are listed, which takes memory for each)
    counts = tree.query_ball_point(places, chord, return_length=True)
    total = int(counts.sum())
    if total == 0:
        return empty_frame(OBSERVATION_COLUMNS)
    if total > limits.MAX_SOUNDING_OBSERVATIONS:
        raise ValueError(
            f"Too many observations of points by soundings: {total:,} (at most "
            f"{limits.MAX_SOUNDING_OBSERVATIONS:,}). Use fewer points, a smaller "
            "radius, or a shorter period."
        )
    near = tree.query_ball_point(places, chord, return_sorted=True)
    point = np.repeat(np.arange(len(points)), counts)
    found = soundings.iloc[np.concatenate(near).astype(int)]
    source = found["source"].to_numpy()
    start = pd.Timestamp(epoch).tz_convert("UTC")
    return gpd.GeoDataFrame(
        {
            "target_hash": points["point_id"].to_numpy()[point],
            "satellite": np.array([s.satellite for s in sources], object)[source],
            "instrument": np.array([s.instrument for s in sources], object)[source],
            **{
                column: start + pd.to_timedelta(found[key].to_numpy(), unit="s")
                for column, key in (
                    ("start", "start"),
                    ("epoch", "time"),
                    ("end", "end"),
                )
            },
        },
        geometry=points.geometry.to_numpy()[point],
        crs="EPSG:4326",
    )


def find_in_region(soundings: pd.DataFrame, cells: gpd.GeoDataFrame) -> np.ndarray:
    """
    Finds which soundings are within any of the cells of a region.

    Args:
        soundings (pandas.DataFrame): The soundings.
        cells (geopandas.GeoDataFrame): The cells.

    Returns:
        numpy.ndarray: Whether each sounding is in the region.
    """
    inside = np.zeros(len(soundings), dtype=bool)
    if soundings.empty or cells.empty:
        return inside
    tree = shapely.STRtree(cells.geometry.to_numpy())
    west, _, east, _ = cells.total_bounds
    # cells of a region across the antimeridian may have longitudes past it
    for shift in (-360, 0, 360):
        longitude = soundings["longitude"].to_numpy() + shift
        if longitude.max() < west or longitude.min() > east:
            continue
        found, _ = tree.query(
            shapely.points(longitude, soundings["latitude"].to_numpy()),
            predicate="intersects",
        )
        inside[found] = True
    return inside


def _shares(values: np.ndarray, edges: np.ndarray) -> List[float]:
    """
    Gets the share of values in each bin (zero without any values).
    """
    counts, _ = np.histogram(values, edges)
    return (counts / max(1, len(values))).tolist()


def count_soundings(  # pylint: disable=too-many-arguments
    soundings: pd.DataFrame,
    sources: List[SoundingSource],
    in_region: np.ndarray,
    radius: float,
    epoch: datetime,
    end: datetime,
) -> SoundingCounts:
    """
    Counts soundings, and those in the region by latitude and local time.

    Args:
        soundings (pandas.DataFrame): The soundings.
        sources (List[SoundingSource]): The instruments of the soundings.
        in_region (numpy.ndarray): Whether each sounding is in the region.
        radius (float): The distance (meters) within which they observe points.
        epoch (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.

    Returns:
        SoundingCounts: The numbers of soundings.
    """
    source = soundings["source"].to_numpy(int)
    rising = soundings["rising"].to_numpy(int) == 1

    def count(mask: np.ndarray) -> List[int]:
        return np.bincount(source[mask], minlength=len(sources)).tolist()

    every, inside, rises = (
        count(np.ones(len(source), dtype=bool)),
        count(in_region),
        count(rising),
    )
    region = soundings[in_region]
    midnight = pd.Timestamp(epoch).tz_convert("UTC")
    hours = (midnight - midnight.normalize()).total_seconds() / 3600
    local_time = (
        hours
        + region["time"].to_numpy(float) / 3600
        + region["longitude"].to_numpy(float) / 15
    ) % 24
    return SoundingCounts(
        radius=radius,
        total=len(soundings),
        in_region=len(region),
        per_day=len(region) / ((end - epoch) / timedelta(days=1)),
        sources=[
            SourceCounts(
                **s.model_dump(),
                soundings=every[i],
                in_region=inside[i],
                rising=rises[i] if s.kind == SoundingKind.occultation else None,
            )
            for i, s in enumerate(sources)
        ],
        latitude_shares=_shares(
            region["latitude"].to_numpy(float),
            np.arange(-90, 90 + LATITUDE_BAND, LATITUDE_BAND),
        ),
        local_time_shares=_shares(local_time, np.linspace(0, 24, LOCAL_TIME_BINS + 1)),
    )


def _add_counts(coverage: dict, observations: gpd.GeoDataFrame) -> None:
    """
    Adds the numbers of `soundings` within the radius of points, and their mean
    over the points of each cell, to the features of a coverage (see
    `coverage.tasks.compute_coverage`).
    """
    counts = observations["target_hash"].value_counts()
    found = []
    for feature in coverage["points"]["features"]:
        properties = feature["properties"]
        properties["soundings"] = int(counts.get(properties["target_hash"], 0))
        found.append(properties["soundings"])
    for feature in coverage["cells"]["features"]:
        properties = feature["properties"]
        indices = coverage["cell_targets"].get(str(properties["cell_id"]))
        properties["soundings"] = (
            float(np.mean([found[i] for i in indices])) if indices else None
        )


@app.task
def combine_soundings_task(  # pylint: disable=too-many-arguments,too-many-locals
    results: list,
    sources: List[dict],
    points: str,
    cells: str,
    start: str,
    end: str,
    radius: float,
    colors: Dict[str, str],
    weighting: str,
    sufficiency: Optional[dict] = None,
    event_response: Optional[dict] = None,
    value: Optional[dict] = None,
) -> str:
    """
    Task to combine the soundings of instruments, and compute how they cover
    points and cells.

    Args:
        results (list): Tagged results of parallel tasks.
        sources (List[dict]): JSON serialized `SoundingSource` of each instrument.
        points (str): GeoJSON serialized points.
        cells (str): GeoJSON serialized cells.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.
        radius (float): The distance (meters) from a point within which a
            sounding observes it.
        colors (Dict[str, str]): Display colors by member satellite name.
        weighting (str): The weighting of points in the summary (see
            `Weighting`).
        sufficiency (Optional[dict]): JSON serialized `SufficiencyOptions`, or
            `None` to skip sampling sufficiency.
        event_response (Optional[dict]): JSON serialized `EventResponseOptions`,
            or `None` to skip event response.
        value (Optional[dict]): JSON serialized `ValueSettings` to measure the
            value of members, or `None`.

    Returns:
        str: JSON serialized `SoundingAnalysisResult`.
    """
    animation = combine_animation(results, start, colors)
    period = (animation.epoch, datetime.fromisoformat(end))
    instruments = [SoundingSource.model_validate(source) for source in sources]
    parts = untag(results, "sounding")
    soundings = pd.DataFrame(
        {
            column: [value for part in parts for value in part[column]]
            for column in SOUNDING_COLUMNS
        }
    ).sort_values(["time", "source"], kind="stable", ignore_index=True)
    transmitters = sorted(soundings["transmitter"].dropna().unique())
    targets = from_geojson(points, columns=["point_id", "geometry"])
    regions = from_geojson(cells, columns=["cell_id", "geometry"])
    observations = observe_points(
        targets, soundings, instruments, radius, animation.epoch
    )
    coverage = compute_coverage(
        aggregate(observations),
        targets,
        regions,
        *period,
        animation.members,
        Weighting(weighting),
        (
            None
            if sufficiency is None
            else SufficiencyOptions.model_validate(sufficiency)
        ),
        event_response=(
            None
            if event_response is None
            else EventResponseOptions.model_validate(event_response)
        ),
    )
    _add_counts(coverage, observations)
    summary = SoundingSummary(
        **dict(coverage.pop("summary")),
        soundings=count_soundings(
            soundings,
            instruments,
            find_in_region(soundings, regions),
            radius,
            *period,
        ),
    )
    if value is not None:
        settings = ValueSettings.model_validate(value)
        summary.member_value = summarize_member_value(
            [total_coverage(observations, targets, *period, settings, aggregate)],
            settings,
        )
    return to_response_json(
        SoundingAnalysisResult(
            **coverage,
            summary=summary,
            soundings=Soundings(
                epoch=animation.epoch,
                sources=instruments,
                transmitters=transmitters,
                transmitter=pd.Index(transmitters, dtype=object)
                .get_indexer(soundings["transmitter"])
                .tolist(),
                **{
                    column: soundings[column].tolist()
                    for column in ("source", "time", "longitude", "latitude", "rising")
                },
            ),
            tracks=animation.tracks,
            colors=animation.colors,
            tatc_version=animation.tatc_version,
        )
    )
