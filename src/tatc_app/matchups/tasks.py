"""
Task specifications for matchup analyses.

Parallel tasks find the observations by satellites of chunks of sites, of the
coverage of radars, and of the path of each flight. The combining task summarizes
them by platform, network, and satellite.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from tatc.analysis import collect_observations, collect_region_observations
from tatc.utils.geometry import hash_geometry

from ..analysis.schemas import ValuedMember
from ..analysis.summary import MemberValueSummary, ValueMetrics, summarize_values
from ..analysis.tasks import combine_animation, deserialize_members, tag, untag
from ..analysis.value import build_member_value
from ..utils.serialization import (
    empty_frame,
    to_geojson,
    to_response_json,
    unpack_frame,
)
from ..worker import app
from .platforms import find_covered, find_passed, sample_path
from .schemas import (
    Flight,
    FlightMatchup,
    FlightPath,
    GroupMatchups,
    MatchupAnalysisResult,
    Matchups,
    MatchupSummary,
    PlatformKind,
    SatelliteMatchups,
)

DAY = 86400

# time (seconds) without an observation of a flight that separates passes of a
# satellite: longer than between the observations of neighboring samples of its
# path, and shorter than from one pass of a satellite to the next
PASS_GAP = 1200

MATCHUP_COLUMNS = [
    "platform",
    "satellite",
    "instrument",
    "start",
    "end",
    "elevation",
    "share",
]


def _to_seconds(times: pd.Series, epoch: datetime) -> np.ndarray:
    """
    Converts times to seconds since an epoch.
    """
    since = pd.to_datetime(times, utc=True) - pd.Timestamp(epoch)
    return since.dt.total_seconds().to_numpy(float).round(3)


def _join_names(names: pd.Series) -> str:
    """
    Joins the (distinct) names of instruments.
    """
    return ", ".join(dict.fromkeys(names))


def _get_shares(observed: np.ndarray, areas: pd.Series) -> pd.Series:
    """
    Gets the shares of areas of coverage that are observed.
    """
    return (observed / areas).astype(float).clip(0, 1).round(4)


def merge_instruments(matchups: pd.DataFrame) -> pd.DataFrame:
    """
    Merges the observations of a place that instruments of a satellite make at
    once into one matchup.

    Args:
        matchups (pandas.DataFrame): The observations (`MATCHUP_COLUMNS`), and of
            radars, also the geometry `observed` and the `area` of the coverage,
            for the share that several instruments observe together.

    Returns:
        pandas.DataFrame: The matchups, sorted by platform, satellite, and start.
    """
    keys = ["platform", "satellite"]
    matchups = matchups.sort_values(keys + ["start"], ignore_index=True)
    if matchups.empty:
        return matchups[MATCHUP_COLUMNS]
    groups = matchups.groupby(keys, sort=False)
    # the latest end of those before
    latest = groups["end"].cummax().groupby([matchups[k] for k in keys]).shift()
    # (NaN, of the first of each place and satellite, begins a matchup)
    begins = ~(matchups["start"] <= latest)
    if begins.all():
        return matchups[MATCHUP_COLUMNS]
    passes = matchups.groupby(begins.cumsum())
    merged = passes.agg(
        {
            "platform": "first",
            "satellite": "first",
            "instrument": _join_names,
            "start": "min",
            "end": "max",
            "elevation": "max",
            "share": "max",
        }
    )
    if "observed" in matchups:
        several = passes.filter(lambda group: len(group) > 1).groupby(begins.cumsum())
        together = several["observed"].agg(
            lambda swaths: shapely.union_all(list(swaths))
        )
        merged.loc[together.index, "share"] = _get_shares(
            compute_area(gpd.GeoSeries(together)), several["area"].first()
        )
    return merged.reset_index(drop=True)[MATCHUP_COLUMNS]


def _dump_matchups(matchups: pd.DataFrame) -> dict:
    """
    Tags matchups with sites and radars to pass to the combining task.
    """
    return tag("matchup", merge_instruments(matchups).to_json(orient="split"))


def _load_matchups(results: list) -> pd.DataFrame:
    """
    Gets the matchups with sites and radars of parallel tasks, in order of start.
    """
    frames = []
    for data in untag(results, "matchup"):
        split = json.loads(data)
        if split["data"]:
            frames.append(pd.DataFrame(split["data"], columns=split["columns"]))
    if not frames:
        return pd.DataFrame(columns=MATCHUP_COLUMNS).astype(
            {"platform": int, "start": float, "end": float}
        )
    matchups = pd.concat(frames, ignore_index=True)
    return matchups.sort_values(["start", "platform"], ignore_index=True)


@app.task
def collect_site_matchups_task(
    sites: str, satellites: List[str], start: str, end: str
) -> dict:
    """
    Task to collect the matchups of satellites with a chunk of sites: their
    observations of each.

    Args:
        sites (str): Packed sites (with their index, `platform`).
        satellites (List[str]): JSON serialized :class:`tatc.schemas.Satellite`
            objects.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.

    Returns:
        dict: Tagged (`matchup`) matchups.
    """
    frame = unpack_frame(sites)
    epoch = datetime.fromisoformat(start)
    # (stations of several networks may be at the same place)
    places = pd.DataFrame(
        {
            "platform": frame["platform"],
            "target_hash": [hash_geometry(point) for point in frame.geometry],
        }
    )
    observations = collect_observations(
        frame[~places["target_hash"].duplicated().to_numpy()],
        deserialize_members(satellites),
        epoch,
        datetime.fromisoformat(end),
        instrument_index=None,
    )
    matched = pd.DataFrame(
        observations[
            ["target_hash", "satellite", "instrument", "start", "end", "platform_alt"]
        ]
    ).merge(places, on="target_hash")
    return _dump_matchups(
        matched.assign(
            start=_to_seconds(matched["start"], epoch),
            end=_to_seconds(matched["end"], epoch),
            elevation=matched["platform_alt"].astype(float).round(2),
            share=np.nan,
        )
    )


def compute_area(geometries: gpd.GeoSeries) -> np.ndarray:
    """
    Computes the areas of geometries in an equal-area projection (cylindrical,
    of a unit sphere).
    """
    return shapely.area(
        shapely.transform(
            geometries.to_numpy(),
            lambda c: np.column_stack(
                [np.radians(c[:, 0]), np.sin(np.radians(c[:, 1]))]
            ),
        )
    )


@app.task
def collect_radar_matchups_task(
    coverage: str, satellite: str, start: str, end: str
) -> dict:
    """
    Task to collect the matchups of a satellite with radars: its observations of
    any of the coverage of each, with the share of its area that it observes.

    Args:
        coverage (str): Packed coverage of radars (with the index of
            each, `platform`).
        satellite (str): JSON serialized :class:`tatc.schemas.Satellite` object.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.

    Returns:
        dict: Tagged (`matchup`) matchups.
    """
    frame = unpack_frame(coverage)
    epoch = datetime.fromisoformat(start)
    places = pd.DataFrame(
        {
            "platform": frame["platform"],
            "target_hash": [hash_geometry(area) for area in frame.geometry],
            "area": compute_area(frame.geometry),
        }
    )
    observations = collect_region_observations(
        list(frame.geometry[~places["target_hash"].duplicated().to_numpy()]),
        deserialize_members([satellite]),
        epoch,
        datetime.fromisoformat(end),
        instrument_index=None,
    )
    observed = pd.DataFrame(
        observations[["target_hash", "satellite", "instrument", "start", "end"]]
    ).assign(observed=observations.geometry.to_numpy())
    matched = observed.merge(places, on="target_hash")
    return _dump_matchups(
        matched.assign(
            start=_to_seconds(matched["start"], epoch),
            end=_to_seconds(matched["end"], epoch),
            elevation=np.nan,
            share=_get_shares(
                compute_area(gpd.GeoSeries(matched["observed"])), matched["area"]
            ),
        )
    )


def _match_passes(
    observations: pd.DataFrame, path: pd.DataFrame, epoch: datetime
) -> List[dict]:
    """
    Groups the observations of samples of a path into the passes of satellites.

    Args:
        observations (pandas.DataFrame): The observations, with the `sample` of
            each, its `start` and `end` (seconds since the epoch), and its `gap`
            (seconds) from the time of the aircraft there.
        path (pandas.DataFrame): The path (see `platforms.sample_path`).
        epoch (datetime.datetime): The reference time.

    Returns:
        List[dict]: The matchups (see `FlightMatchup`), with their `samples`.
    """
    matchups = []
    # each sample represents the path halfway to those next to it
    times = path["time"].to_numpy(float)
    middles = (times[:-1] + times[1:]) / 2
    begins, ends = np.append(times[0], middles), np.append(middles, times[-1])
    for satellite, own in observations.groupby("satellite", sort=False):
        own = own.sort_values("start")
        # a pass begins if well after the end of every observation before
        latest = own["end"].cummax().shift()
        passes = (own["start"] - latest > PASS_GAP).cumsum()
        for _, group in own.groupby(passes):
            samples = np.unique(group["sample"])
            closest = group.loc[group["gap"].idxmin()]
            # runs of neighboring samples
            runs = np.split(samples, np.flatnonzero(np.diff(samples) > 1) + 1)
            parts = [[float(begins[run[0]]), float(ends[run[-1]])] for run in runs]

            def at(value: float) -> datetime:
                return epoch + timedelta(seconds=float(value))

            matchups.append(
                {
                    "satellite": satellite,
                    "instrument": _join_names(group["instrument"]),
                    "start": at(group["start"].min()),
                    "end": at(group["end"].max()),
                    "flight_start": at(parts[0][0]),
                    "flight_end": at(parts[-1][1]),
                    "parts": parts,
                    "time_difference": round(float(closest["gap"]), 1),
                    "length": float(path["length"].iloc[samples].sum()),
                    "elevation": round(float(closest["platform_alt"]), 2),
                    "samples": samples.tolist(),
                }
            )
    return matchups


@app.task
def collect_flight_matchups_task(  # pylint: disable=too-many-arguments
    index: int,
    flight: str,
    satellites: List[str],
    start: str,
    end: str,
    max_time_difference: float,
) -> dict:
    """
    Task to collect the matchups of satellites with a flight: their observations
    of the ground along its path, within a time of the aircraft there.

    Args:
        index (int): The index of the flight.
        flight (str): JSON serialized `Flight`.
        satellites (List[str]): JSON serialized :class:`tatc.schemas.Satellite`
            objects.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.
        max_time_difference (float): The greatest time difference (seconds).

    Returns:
        dict: Tagged (`flight`) index of the flight and its matchups.
    """
    epoch = datetime.fromisoformat(start)
    difference = timedelta(seconds=max_time_difference)
    path = sample_path(Flight.model_validate_json(flight), epoch)
    places = gpd.GeoSeries.from_xy(path["longitude"], path["latitude"], crs="EPSG:4326")
    # (a flight may pass a place more than once)
    samples = pd.DataFrame(
        {
            "sample": range(len(path)),
            "time": path["time"],
            "target_hash": [hash_geometry(place) for place in places],
        }
    )
    observations = collect_observations(
        list(places[~samples["target_hash"].duplicated()]),
        deserialize_members(satellites),
        max(epoch, epoch + timedelta(seconds=path["time"].iloc[0]) - difference),
        min(
            datetime.fromisoformat(end),
            epoch + timedelta(seconds=path["time"].iloc[-1]) + difference,
        ),
        instrument_index=None,
    )
    observed = pd.DataFrame(observations.drop(columns="geometry")).assign(
        start=_to_seconds(observations["start"], epoch),
        end=_to_seconds(observations["end"], epoch),
    )
    observed = observed.merge(samples, on="target_hash")
    gap = np.maximum(
        np.maximum(
            observed["start"] - observed["time"], observed["time"] - observed["end"]
        ),
        0,
    )
    observed = observed.assign(gap=gap)[gap <= max_time_difference]
    matchups = _match_passes(observed.reset_index(drop=True), path, epoch)
    for matchup in matchups:
        for key in ("start", "end", "flight_start", "flight_end"):
            matchup[key] = matchup[key].isoformat()
    return tag("flight", {"index": index, "matchups": matchups})


def measure_matched(path: pd.DataFrame, matchups: List[dict]) -> float:
    """
    Measures the length (meters) of a path that any matchup has in common.

    Args:
        path (pandas.DataFrame): The path (see `platforms.sample_path`).
        matchups (List[dict]): The matchups (see `collect_flight_matchups_task`).

    Returns:
        float: The length.
    """
    matched = np.zeros(len(path), dtype=bool)
    for matchup in matchups:
        matched[matchup["samples"]] = True
    return float(path["length"][matched].sum())


def build_flight(
    flight: Flight,
    matchups: List[dict],
    epoch: datetime,
    points: gpd.GeoDataFrame,
    coverage: gpd.GeoDataFrame,
) -> FlightPath:
    """
    Builds the path of a flight, with its matchups and the sites and radars that
    it passes.

    Args:
        flight (Flight): The flight.
        matchups (List[dict]): Its matchups (see `collect_flight_matchups_task`).
        epoch (datetime.datetime): The reference time.
        points (geopandas.GeoDataFrame): The sites and radars.
        coverage (geopandas.GeoDataFrame): The coverage of radars.

    Returns:
        FlightPath: The path.
    """
    path = sample_path(flight, epoch)
    covered = [
        (int(platform), find_covered(path, area))
        for platform, area in zip(coverage["platform"], coverage.geometry)
    ]
    crossed = [(platform, within) for platform, within in covered if within.any()]
    in_coverage = np.any([within for _, within in crossed], axis=0)
    return FlightPath(
        name=flight.name,
        start=epoch + timedelta(seconds=path["time"].iloc[0]),
        end=epoch + timedelta(seconds=path["time"].iloc[-1]),
        length=path["length"].sum(),
        positions=np.column_stack(
            [
                path["time"].round(1),
                path["longitude"].round(5),
                path["latitude"].round(5),
                path["altitude"].round(1),
            ]
        )
        .ravel()
        .tolist(),
        matchups=sorted(
            (
                FlightMatchup(**{k: v for k, v in m.items() if k != "samples"})
                for m in matchups
            ),
            key=lambda m: m.start,
        ),
        matched_length=measure_matched(path, matchups),
        sites=find_passed(
            path,
            points[points["kind"] == PlatformKind.site.value],
            flight.swath_width / 2,
        ),
        radars=[platform for platform, _ in crossed],
        radar_length=path["length"][in_coverage].sum() if crossed else 0,
    )


def summarize_platforms(
    points: gpd.GeoDataFrame, matchups: pd.DataFrame
) -> gpd.GeoDataFrame:
    """
    Adds the statistics of matchups to sites and radars: their number, that of
    the satellites in them, the time (seconds) of the first, and the mean time from
    the start of one to that of the next.
    """
    groups = matchups.groupby("platform")
    counts = groups.size().reindex(points.index, fill_value=0)
    first = groups["start"].min().reindex(points.index)
    last = groups["start"].max().reindex(points.index)
    return points.assign(
        matchups=counts.astype(int),
        satellites=groups["satellite"]
        .nunique()
        .reindex(points.index, fill_value=0)
        .astype(int),
        first=first.astype(float),
        interval=((last - first) / (counts - 1).where(counts > 1))
        .astype(float)
        .round(1),
    )


def _optional(value: float) -> Optional[float]:
    return None if pd.isna(value) else float(value)


def _summarize_satellites(
    members: List[str],
    matchups: pd.DataFrame,
    kinds: pd.Series,
    flights: List[FlightPath],
) -> List[SatelliteMatchups]:
    """
    Summarizes the matchups of each satellite.
    """
    summaries = []
    for member in members:
        own = matchups["platform"][matchups["satellite"] == member]
        own_kinds = kinds.reindex(own).to_numpy()
        sites = own[own_kinds == PlatformKind.site.value]
        radars = own[own_kinds == PlatformKind.radar.value]
        counts = [
            sum(matchup.satellite == member for matchup in flight.matchups)
            for flight in flights
        ]
        summaries.append(
            SatelliteMatchups(
                satellite=member,
                sites=sites.nunique(),
                site_matchups=len(sites),
                radars=radars.nunique(),
                radar_matchups=len(radars),
                flights=sum(count > 0 for count in counts),
                flight_matchups=sum(counts),
            )
        )
    return summaries


def summarize_matchups(  # pylint: disable=too-many-arguments
    points: gpd.GeoDataFrame,
    matchups: pd.DataFrame,
    flights: List[FlightPath],
    groups: List[tuple],
    members: List[str],
    blind_radars: int,
    duration: float,
) -> MatchupSummary:
    """
    Summarizes matchups.

    Args:
        points (geopandas.GeoDataFrame): The sites and radars, with their
            statistics (see `summarize_platforms`).
        matchups (pandas.DataFrame): The matchups with them.
        flights (List[FlightPath]): The flights, with their matchups.
        groups (List[tuple]): The name and kind of each network, and of other
            sites and radars.
        members (List[str]): The names of satellites.
        blind_radars (int): The number of radars without coverage.
        duration (float): The analysis period (seconds).

    Returns:
        MatchupSummary: The summary.
    """
    days = duration / DAY

    def per_day(own: pd.DataFrame) -> Optional[float]:
        return float(own["matchups"].mean() / days) if len(own) else None

    sites = points[points["kind"] == PlatformKind.site.value]
    radars = points[points["kind"] == PlatformKind.radar.value]
    interval, histogram = summarize_values(
        sites["interval"].to_numpy(float), np.ones(len(sites))
    )
    length = sum(flight.length for flight in flights)
    summaries = []
    for name, kind in groups:
        own = points[(points["group"] == name) & (points["kind"] == kind)]
        summaries.append(
            GroupMatchups(
                name=name,
                kind=kind,
                platforms=len(own),
                matched=int((own["matchups"] > 0).sum()),
                matchups=int(own["matchups"].sum()),
                per_day=per_day(own) or 0,
                interval=_optional(own["interval"].mean()),
            )
        )
    return MatchupSummary(
        sites=len(sites),
        matched_sites=int((sites["matchups"] > 0).sum()),
        site_matchups=int(sites["matchups"].sum()),
        site_matchups_per_day=per_day(sites),
        site_interval=interval,
        site_interval_histogram=histogram,
        radars=len(radars),
        matched_radars=int((radars["matchups"] > 0).sum()),
        blind_radars=blind_radars,
        radar_matchups=int(radars["matchups"].sum()),
        radar_matchups_per_day=per_day(radars),
        radar_share=_optional(matchups["share"].astype(float).mean()),
        flights=len(flights),
        matched_flights=sum(bool(flight.matchups) for flight in flights),
        flight_matchups=sum(len(flight.matchups) for flight in flights),
        flight_share=(
            sum(flight.matched_length for flight in flights) / length
            if flights
            else None
        ),
        groups=summaries,
        satellites=_summarize_satellites(members, matchups, points["kind"], flights),
        duration=duration,
    )


def _get_metrics(summary: MatchupSummary) -> ValueMetrics:
    """
    Gets the metrics of matchups by which to measure the value of members: those
    of the kinds of platforms analyzed.
    """
    metrics = {}
    if summary.sites:
        metrics.update(
            matched_sites=summary.matched_sites / summary.sites,
            site_matchups_per_day=summary.site_matchups_per_day,
            site_interval=summary.site_interval and summary.site_interval.mean,
        )
    if summary.radars:
        metrics.update(
            matched_radars=summary.matched_radars / summary.radars,
            radar_matchups_per_day=summary.radar_matchups_per_day,
        )
    if summary.flights:
        metrics.update(
            flight_share=summary.flight_share,
            flight_matchups=summary.flight_matchups,
        )
    return ValueMetrics(**metrics)


def value_members(  # pylint: disable=too-many-arguments
    design: MatchupSummary,
    valued: List[ValuedMember],
    points: gpd.GeoDataFrame,
    matchups: pd.DataFrame,
    flights: List[FlightPath],
    passes: List[List[dict]],
    routes: List[Flight],
    epoch: datetime,
) -> MemberValueSummary:
    """
    Measures the value of members of a design, by the matchups that the others
    have without each.

    Args:
        design (MatchupSummary): The summary with every member.
        valued (List[ValuedMember]): The members whose value to measure.
        points (geopandas.GeoDataFrame): The sites and radars.
        matchups (pandas.DataFrame): The matchups with them.
        flights (List[FlightPath]): The flights, with their matchups.
        passes (List[List[dict]]): The matchups of each flight (see
            `collect_flight_matchups_task`).
        routes (List[Flight]): The flights of the request.
        epoch (datetime.datetime): The reference time.

    Returns:
        MemberValueSummary: The value of each member.
    """
    paths = [sample_path(route, epoch) for route in routes]
    metrics = [_get_metrics(design)]
    for member in valued:
        others = matchups[~matchups["satellite"].isin(member.satellites)]
        without = [
            flight.model_copy(
                update={
                    "matchups": [
                        m
                        for m in flight.matchups
                        if m.satellite not in member.satellites
                    ],
                    "matched_length": measure_matched(
                        path,
                        [m for m in own if m["satellite"] not in member.satellites],
                    ),
                }
            )
            for flight, path, own in zip(flights, paths, passes)
        ]
        metrics.append(
            _get_metrics(
                summarize_matchups(
                    summarize_platforms(points, others),
                    others,
                    without,
                    [],
                    [],
                    design.blind_radars,
                    design.duration,
                )
            )
        )
    return build_member_value(metrics, valued)


def _build_timeline(
    matchups: pd.DataFrame, epoch: datetime, count: int, members: List[str]
) -> Matchups:
    """
    Builds the timeline of matchups with sites and radars.
    """
    instruments = list(dict.fromkeys(matchups["instrument"]))
    return Matchups(
        epoch=epoch,
        targets=[str(i) for i in range(count)],
        members=members,
        target=matchups["platform"].astype(int).tolist(),
        member=pd.Index(members).get_indexer(matchups["satellite"]).tolist(),
        start=matchups["start"].tolist(),
        end=matchups["end"].tolist(),
        instruments=instruments,
        instrument=pd.Index(instruments, dtype=object)
        .get_indexer(matchups["instrument"])
        .tolist(),
        elevation=[_optional(value) for value in matchups["elevation"]],
        share=[_optional(value) for value in matchups["share"]],
    )


@app.task
def combine_matchups_task(  # pylint: disable=too-many-arguments,too-many-locals
    results: list,
    points: str,
    coverage: str,
    groups: List[list],
    flights: List[str],
    start: str,
    end: str,
    max_time_difference: float,
    colors: Dict[str, str],
    valued: Optional[List[dict]] = None,
) -> str:
    """
    Task to combine the matchups of satellites with sites, radars, and flights.

    Args:
        results (list): Tagged results of parallel tasks.
        points (str): Packed sites, followed by radars.
        coverage (str): Packed coverage of radars.
        groups (List[list]): The name and kind of each network, and of other
            sites and radars.
        flights (List[str]): JSON serialized `Flight` objects.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.
        max_time_difference (float): The greatest time difference (seconds) from
            an aircraft.
        colors (Dict[str, str]): Display colors by member satellite name.
        valued (Optional[List[dict]]): JSON serialized `ValuedMember` objects
            whose value to measure, or `None`.

    Returns:
        str: JSON serialized `MatchupAnalysisResult`.
    """
    animation = combine_animation(results, start, colors)
    matchups = _load_matchups(results)
    areas = unpack_frame(coverage, empty_frame(["platform"]))
    frame = summarize_platforms(
        unpack_frame(points, empty_frame(["name", "station", "group", "kind"])),
        matchups,
    )
    routes = [Flight.model_validate_json(flight) for flight in flights]
    passes = [[] for _ in routes]
    for data in untag(results, "flight"):
        passes[data["index"]] += data["matchups"]
    paths = [
        build_flight(route, own, animation.epoch, frame, areas)
        for route, own in zip(routes, passes)
    ]
    shares = matchups["share"].astype(float).groupby(matchups["platform"]).mean()
    # (coverage across the antimeridian is of several polygons)
    areas = areas.explode(ignore_index=True)
    labels = areas["platform"].astype(int)
    parts = areas.groupby("platform").cumcount()
    cell_ids = [f"{i}-{n}" if n else str(i) for i, n in zip(labels, parts)]
    areas = areas.assign(
        cell_id=cell_ids,
        share=shares.reindex(labels).round(4).to_numpy(),
        **{
            key: frame[key].reindex(labels).to_numpy()
            for key in ("name", "matchups", "interval")
        },
    ).drop(columns="platform")
    duration = (datetime.fromisoformat(end) - animation.epoch).total_seconds()
    summary = summarize_matchups(
        frame,
        matchups,
        paths,
        [tuple(group) for group in groups],
        animation.members,
        int((frame["kind"] == PlatformKind.radar.value).sum()) - labels.nunique(),
        duration,
    )
    if valued is not None:
        summary.member_value = value_members(
            summary,
            [ValuedMember.model_validate(member) for member in valued],
            frame,
            matchups,
            paths,
            passes,
            routes,
            animation.epoch,
        )
    return to_response_json(
        MatchupAnalysisResult(
            points=json.loads(to_geojson(frame)),
            cells=json.loads(to_geojson(areas)),
            cell_targets={i: [int(label)] for i, label in zip(cell_ids, labels)},
            timeline=_build_timeline(
                matchups, animation.epoch, len(frame), animation.members
            ),
            flights=paths,
            max_time_difference=max_time_difference,
            summary=summary,
            tracks=animation.tracks,
            colors=animation.colors,
            tatc_version=animation.tatc_version,
        )
    )
