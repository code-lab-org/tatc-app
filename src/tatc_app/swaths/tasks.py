"""
Task specifications for analyses of ground track swaths, optionally over a
region.

The sample times are split into windows, analyzed in parallel: each
collects the footprints of member satellites at its times, clipped to the
region if any (and those of the following `max_time_difference`, to pair
them with coincident footprints), and the observations of the region. The
combining task merges the swath segments of the windows (over the
animation), the areas observed by the times of a coverage curve, and the
observations.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import AwareDatetime
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from tatc.analysis import (
    collect_region_observations,
    find_coincident_ground_track,
)

from ..analysis.settings import AnalysisSettings
from ..analysis.summary import COVERAGE_SAMPLES
from ..analysis.tasks import (
    combine_animation,
    deserialize_members,
    parse_times,
    tag,
    untag,
)
from ..utils.serialization import (
    concat,
    empty_frame,
    pack_frame,
    to_geojson,
    to_response_json,
    unpack_frame,
)
from ..worker import app
from .footprints import collect_step_footprints
from .schemas import RegionObservation, SwathAnalysisResult
from .summary import curve_seconds, seconds_since, summarize_region

# number of time steps of each window analyzed in parallel
WINDOW_STEPS = int(os.getenv("TATC_SWATH_WINDOW_STEPS", "1440"))

SWATH_COLUMNS = ["satellite", "instrument", "segment", "start", "end", "geometry"]
PAIR_COLUMNS = ["satellite_1", "satellite_2", "segment", "start", "end", "geometry"]
PIECE_COLUMNS = ["bin", "geometry"]
OBSERVATION_COLUMNS = [
    "target_hash",
    "satellite",
    "instrument",
    "start",
    "epoch",
    "end",
    "geometry",
]


def _dissolve_pieces(
    frame: gpd.GeoDataFrame, times: pd.Series, start: datetime, end: datetime
) -> gpd.GeoDataFrame:
    """
    Dissolves footprints (or overlaps) into one piece for each time of a
    coverage curve: the first curve time at or after its time.
    """
    if frame.empty:
        return empty_frame(PIECE_COLUMNS)
    bins = np.searchsorted(
        curve_seconds(start, end), seconds_since(times, start), "left"
    )
    pieces = gpd.GeoDataFrame(
        {"bin": np.minimum(bins, COVERAGE_SAMPLES)},
        geometry=frame.geometry.to_numpy(),
        crs="EPSG:4326",
    )
    return pieces.dissolve(by="bin", as_index=False)[PIECE_COLUMNS]


def _segment(times: pd.Series, start: datetime, segment: timedelta) -> np.ndarray:
    """
    Gets the display segment of times (samples on a boundary belong to the
    preceding segment).
    """
    elapsed = pd.to_datetime(times, utc=True) - pd.Timestamp(start).tz_convert("UTC")
    return (
        ((elapsed - pd.Timedelta(1, "ns")) // pd.Timedelta(segment))
        .clip(lower=0)
        .astype(int)
        .to_numpy()
    )


class SwathSettings(AnalysisSettings):
    """
    Settings of a swath analysis.
    """

    # the GeoJSON geometry of the region, or `None` for unclipped swaths
    region: Optional[dict] = None
    # the time step (over which footprints sweep)
    step: timedelta
    # the duration of each swath segment, or `None` to give none
    segment: Optional[timedelta] = None
    # the instrument, or `None` for all
    instrument_index: Optional[int] = None
    # the end of the animation, after which segments are not given
    display_end: AwareDatetime
    # the maximum time difference of coincident footprints, or `None` not to find
    # them
    max_time_difference: Optional[timedelta] = None
    # the platform of each member, by name, if coincident footprints are between
    # systems
    platform_systems: Optional[Dict[str, str]] = None
    # the index of the satellite or constellation of each member, by name
    member_systems: Dict[str, int] = {}

    @property
    def geometry(self) -> Optional[Union[Polygon, MultiPolygon]]:
        """
        The geometry of the region, if any.
        """
        return None if self.region is None else shape(self.region)


def analyze_window(  # pylint: disable=too-many-locals
    members: list,
    times: pd.DatetimeIndex,
    window_end: datetime,
    settings: SwathSettings,
) -> Dict[str, pd.DataFrame]:
    """
    Analyzes a window of times: the footprints of the members at the times
    before the window's end (its own times), clipped to the region if any,
    as swath segments over the animation; with a region, the pieces of its
    area observed by each time of the coverage curve and its observations
    in the window; and, with a maximum time difference, the coincident
    footprints whose earlier time is the window's own (paired with
    footprints up to that difference after it).

    Args:
        members (list): The member satellites.
        times (pandas.DatetimeIndex): The times of the window: its own, and
            those of the following maximum time difference.
        window_end (datetime.datetime): The end of the window (exclusive).
        settings (SwathSettings): The settings.

    Returns:
        Dict[str, pandas.DataFrame]: the `swaths`; with a region, its `area`
            pieces and `observations`; and (with a maximum time difference)
            coincident `pairs` (dissolved), `common` area pieces, and
            `differences` of the window.
    """
    start, end = settings.period
    region, step, segment = settings.geometry, settings.step, settings.segment
    display_end, instrument_index = settings.display_end, settings.instrument_index
    own_times = times[times < window_end]
    footprints = collect_step_footprints(members, times, step, instrument_index, region)
    own = (
        footprints[footprints.time.isin(own_times)]
        if not footprints.empty
        else footprints
    )
    shown = own[own.time <= pd.Timestamp(display_end)] if not own.empty else own
    result = {
        "swaths": (
            _swath_segments(shown, start, display_end, step, segment)
            if segment is not None
            else empty_frame(SWATH_COLUMNS)
        )
    }
    if region is not None:
        result["area"] = _dissolve_pieces(own, own.get("time"), start, end)
        result["observations"] = _region_observations(
            region, members, own_times, step, end, instrument_index
        )
    if settings.max_time_difference is not None:
        pairs = _coincident_pairs(
            footprints,
            own_times,
            settings.max_time_difference,
            settings.platform_systems,
        )
        # coincident segments over the animation (each shows at its later time)
        shown_pairs = (
            pairs[pd.to_datetime(pairs.time_2, utc=True) <= pd.Timestamp(display_end)]
            if not pairs.empty and segment is not None
            else pairs.iloc[0:0]
        )
        result["pairs"] = _pair_segments(shown_pairs, start, segment)
        result["common"] = _dissolve_pieces(pairs, pairs.get("time_2"), start, end)
        result["differences"] = pd.DataFrame(
            {
                "seconds": (
                    np.abs(pd.to_timedelta(pairs["time_difference"]).dt.total_seconds())
                    if not pairs.empty
                    else []
                )
            }
        )
    return result


def _swath_segments(
    footprints: gpd.GeoDataFrame,
    start: datetime,
    end: datetime,
    step: timedelta,
    segment: timedelta,
) -> gpd.GeoDataFrame:
    """
    Dissolves footprints into swath segments of each instrument of each
    satellite, from the start of the analysis to an end.
    """
    if footprints.empty:
        return empty_frame(SWATH_COLUMNS)
    track = footprints.assign(
        segment=_segment(footprints.time, start, segment),
        start=footprints.time - step / 2,
        end=footprints.time + step / 2,
    )
    swaths = track.dissolve(
        by=["satellite", "instrument", "segment"],
        aggfunc={"start": "min", "end": "max"},
        as_index=False,
    )
    swaths["start"] = swaths["start"].clip(lower=pd.Timestamp(start))
    swaths["end"] = swaths["end"].clip(upper=pd.Timestamp(end))
    return swaths[SWATH_COLUMNS]


def _region_observations(  # pylint: disable=too-many-arguments
    region: Union[Polygon, MultiPolygon],
    members: list,
    own_times: pd.DatetimeIndex,
    step: timedelta,
    end: datetime,
    instrument_index: Optional[int],
) -> gpd.GeoDataFrame:
    """
    Collects the observations of the region by members over the span of a
    window's own times, to the next window's first time (a step after its
    last, or the end of the analysis), with the region's representative
    point as geometry (its swaths are not needed, and observations split
    between windows are merged when aggregated).
    """
    if len(own_times) == 0:
        return empty_frame(OBSERVATION_COLUMNS)
    window_start = own_times[0].to_pydatetime()
    window_end = min(own_times[-1].to_pydatetime() + step, end)
    if window_end <= window_start:
        return empty_frame(OBSERVATION_COLUMNS)
    observations = collect_region_observations(
        region, members, window_start, window_end, instrument_index
    )
    if observations.empty:
        return empty_frame(OBSERVATION_COLUMNS)
    observations = observations.set_geometry(
        [region.representative_point()] * len(observations), crs="EPSG:4326"
    )
    return observations[OBSERVATION_COLUMNS]


def _coincident_pairs(
    footprints: gpd.GeoDataFrame,
    own_times: pd.DatetimeIndex,
    max_time_difference: timedelta,
    systems: Optional[Dict[str, str]],
) -> gpd.GeoDataFrame:
    """
    Finds the pairs of coincident footprints whose earlier time is one of a
    window's own times, between systems if given.
    """
    empty = gpd.GeoDataFrame(
        {
            "time_1": pd.Series([], dtype="datetime64[ns, UTC]"),
            "time_2": pd.Series([], dtype="datetime64[ns, UTC]"),
            "satellite_1": [],
            "satellite_2": [],
            "time_difference": pd.Series([], dtype="timedelta64[ns]"),
        },
        geometry=[],
        crs="EPSG:4326",
    )
    if footprints.empty:
        return empty
    pairs = find_coincident_ground_track(
        footprints, max_time_difference=max_time_difference
    )
    if pairs.empty:
        return empty
    pairs = pairs[pairs.time_1.isin(own_times)]
    if systems is not None:
        pairs = pairs[
            pairs.satellite_1.map(systems).to_numpy()
            != pairs.satellite_2.map(systems).to_numpy()
        ]
    return pairs.reset_index(drop=True)


def _pair_segments(
    pairs: gpd.GeoDataFrame, start: datetime, segment: timedelta
) -> gpd.GeoDataFrame:
    """
    Dissolves coincident footprints into segments of each pair of
    satellites (by the later time of each pair), from the earliest to the
    latest time of their footprints.
    """
    if pairs.empty:
        return empty_frame(PAIR_COLUMNS)
    names = np.sort(pairs[["satellite_1", "satellite_2"]].to_numpy(dtype=str), axis=1)
    frame = gpd.GeoDataFrame(
        {
            "satellite_1": names[:, 0],
            "satellite_2": names[:, 1],
            "segment": _segment(pairs.time_2, start, segment),
            "start": pd.to_datetime(pairs.time_1, utc=True),
            "end": pd.to_datetime(pairs.time_2, utc=True),
        },
        geometry=pairs.geometry.to_numpy(),
        crs="EPSG:4326",
    )
    return frame.dissolve(
        by=["satellite_1", "satellite_2", "segment"],
        aggfunc={"start": "min", "end": "max"},
        as_index=False,
    )[PAIR_COLUMNS]


@app.task
def collect_swath_window_task(
    members: List[str], times: List[str], window_end: str, settings: dict
) -> list:
    """
    Task to analyze a window of times of the swaths of member satellites
    (see `analyze_window`).

    Args:
        members (List[str]): JSON serialized member satellites.
        times (List[str]): ISO 8601 serialized times of the window.
        window_end (str): ISO 8601 serialized end of the window.
        settings (dict): JSON serialized `SwathSettings`.

    Returns:
        list: Tagged serialized results of the window.
    """
    results = analyze_window(
        deserialize_members(members),
        parse_times(times),
        datetime.fromisoformat(window_end),
        SwathSettings.model_validate(settings),
    )
    return [
        tag(
            f"swath-{kind}",
            (
                frame.to_json(orient="records")
                if kind == "differences"
                else pack_frame(frame)
            ),
        )
        for kind, frame in results.items()
    ]


def _frames(results: list, kind: str, *columns) -> gpd.GeoDataFrame:
    """
    Concatenates the frames of a kind of the windows, with the columns (and those of
    them that are date times) of none.
    """
    return concat(
        unpack_frame(data, empty_frame(*columns))
        for data in untag(results, f"swath-{kind}")
    )


@app.task
def combine_swaths_task(results: list, settings: dict) -> str:
    """
    Task to combine the windows of a swath analysis (and the orbit tracks of
    member satellites).

    Args:
        results (list): Tagged results of parallel tasks.
        settings (dict): JSON serialized `SwathSettings`.

    Returns:
        str: JSON serialized `SwathAnalysisResult`.
    """
    options = SwathSettings.model_validate(settings)
    animation = combine_animation(results, options)
    swaths = _merge_segments(
        _frames(results, "swaths", SWATH_COLUMNS, ["start", "end"]),
        ["satellite", "instrument", "segment"],
        SWATH_COLUMNS,
    )
    result = {
        "swaths": json.loads(to_geojson(swaths.drop(columns="segment"))),
        "systems": options.member_systems,
        **animation.fields,
    }
    if options.region is not None:
        result |= _region_results(results, options)
    return to_response_json(SwathAnalysisResult(**result))


def _region_results(results: list, settings: SwathSettings) -> dict:
    """
    Combines the results of the windows over a region: the region, its
    coincident swath segments, its observations, and the summary of its
    coverage (fields of a `SwathAnalysisResult`).
    """
    geometry = settings.geometry
    start_time, end_time = settings.period
    observations = _frames(
        results,
        "observations",
        OBSERVATION_COLUMNS,
        ["start", "epoch", "end"],
    )
    pairs = common = differences = None
    if settings.max_time_difference is not None:
        pairs = _merge_segments(
            _frames(results, "pairs", PAIR_COLUMNS, ["start", "end"]),
            ["satellite_1", "satellite_2", "segment"],
            PAIR_COLUMNS,
        )
        common = _frames(results, "common", PIECE_COLUMNS)
        differences = np.array(
            [
                row["seconds"]
                for data in untag(results, "swath-differences")
                for row in json.loads(data)
            ],
            dtype=float,
        )
    summary, aggregated = summarize_region(
        geometry,
        _frames(results, "area", PIECE_COLUMNS),
        observations,
        start_time,
        end_time,
        common,
        differences,
    )
    return {
        "region": {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "geometry": mapping(geometry), "properties": {}}
            ],
        },
        "coincident": (
            None
            if pairs is None
            else json.loads(to_geojson(pairs.drop(columns="segment")))
        ),
        "observations": [
            RegionObservation(
                satellite=str(row.satellite),
                instrument=str(row.instrument),
                start=float(s),
                end=float(e),
            )
            for row, s, e in zip(
                aggregated.itertuples(),
                (
                    seconds_since(aggregated["start"], start_time)
                    if not aggregated.empty
                    else []
                ),
                (
                    seconds_since(aggregated["end"], start_time)
                    if not aggregated.empty
                    else []
                ),
            )
        ],
        "summary": summary,
    }


def _merge_segments(
    frame: gpd.GeoDataFrame, by: List[str], columns: List[str]
) -> gpd.GeoDataFrame:
    """
    Merges the segments of windows (a segment split between two windows is
    dissolved into one), sorted by start.
    """
    if frame.empty:
        return empty_frame(columns)
    merged = frame.dissolve(
        by=by, aggfunc={"start": "min", "end": "max"}, as_index=False
    )
    return merged[columns].sort_values("start", ignore_index=True)
