"""
Task specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import functools
import json
from datetime import datetime, timedelta
from typing import Callable, Iterable, Iterator, List, NamedTuple, Optional, Tuple

import geopandas as gpd
import numpy as np
import pandas as pd
from tatc.analysis import (
    collect_crosslinks,
    collect_downlinks,
    collect_observations,
    collect_orbit_track,
    collect_relay_contacts,
    compute_latencies,
    grid_latencies,
    reduce_latencies,
)
from tatc.schemas import Crosslinks, DataFlow, GroundStation, Relay, Satellite

from ..analysis.response import compute_delivery_response, grid_response
from ..analysis.schemas import EventResponseOptions, ValuedMember, get_display_times
from ..analysis.summary import (
    DataFlowSummary,
    DeliveryRoutes,
    MemberKind,
    Weighting,
    seconds,
    summarize_latency,
    summarize_response,
    summarize_stations,
)
from ..analysis.tasks import (
    combine_animation,
    deserialize_members,
    get_cell_targets,
    tag,
    untag,
)
from ..analysis.timeline import Timeline, build_timeline
from ..analysis.tracks import OrbitTracks, build_member_track
from ..analysis.value import (
    Totals,
    ValueSettings,
    summarize_member_value,
    total_metrics,
)
from ..generation.schemas import TimeGenerator
from ..utils.serialization import (
    concat,
    empty_frame,
    from_geojson,
    to_geojson,
    to_response_json,
)
from ..worker import app
from .flow import Flow, FlowAnalysis, get_volume
from .schemas import LatencyAnalysisResult

LATENCY_COLUMNS = [
    "target_hash",
    "satellite",
    "instrument",
    "ground_station",
    "observed",
    "downlinked",
    "latency",
    "geometry",
]
CONTACT_COLUMNS = ["ground_station", "satellite", "start", "end", "geometry"]
RELAY_CONTACT_COLUMNS = [
    "relay",
    "relay_satellite",
    "satellite",
    "start",
    "end",
    "geometry",
]


class Links(NamedTuple):
    """
    The links of satellites that carry their data to the ground: `downlinks`
    to ground stations and through relays (with a `relay`), and `crosslinks`
    between them (`None` for no crosslinks).
    """

    downlinks: gpd.GeoDataFrame
    crosslinks: Optional[gpd.GeoDataFrame]


class Outcome(NamedTuple):
    """
    The outcome of a design: the `latencies` of observations, and the `volume`
    (bits) of data delivered (`None` without a data flow).
    """

    latencies: gpd.GeoDataFrame
    volume: Optional[float] = None


def parse_latencies(data: str = '{"features": []}') -> gpd.GeoDataFrame:
    """
    Deserializes the latencies of observations (by default, of none).
    """
    return from_geojson(
        data,
        datetimes=["observed", "downlinked"],
        timedeltas=["latency"],
        columns=LATENCY_COLUMNS,
    )


def collect_links(  # pylint: disable=too-many-arguments
    satellites: List[Satellite],
    stations: List[GroundStation],
    start: datetime,
    end: datetime,
    *,
    relays: Optional[List[Relay]] = None,
    crosslinks: Optional[Crosslinks] = None,
) -> Links:
    """
    Collects the links of satellites with ground stations, relays, and each
    other.

    Args:
        satellites (List[tatc.schemas.Satellite]): The satellites.
        stations (List[tatc.schemas.GroundStation]): The ground stations.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        relays (Optional[List[tatc.schemas.Relay]]): The relays, if any.
        crosslinks (Optional[tatc.schemas.Crosslinks]): The crosslinks between
            the satellites, if any.

    Returns:
        Links: The links.
    """
    frames = []
    if stations:
        downlinks = collect_downlinks(stations, satellites, start, end)
        if relays:
            downlinks = downlinks.assign(relay=None, relay_satellite=None)
        frames.append(downlinks)
    if relays:
        frames.append(collect_relay_contacts(relays, satellites, start, end))
    found = None
    if crosslinks is not None:
        indices = {satellite.name: i for i, satellite in enumerate(satellites)}
        found = collect_crosslinks(
            satellites,
            start,
            end,
            links=crosslinks.links,
            pairs=(
                None
                if crosslinks.pairs is None
                else np.array(
                    [[indices[name] for name in pair] for pair in crosslinks.pairs],
                    dtype=int,
                ).reshape(-1, 2)
            ),
            min_grazing_altitude=crosslinks.min_grazing_altitude,
            max_range=crosslinks.max_range,
            plane_tolerance=crosslinks.plane_tolerance,
        )
    return Links(concat(frames), found)


@functools.lru_cache(maxsize=2)
def _collect_links_cached(  # pylint: disable=too-many-arguments
    satellites: Tuple[str, ...],
    stations: Tuple[str, ...],
    relays: Tuple[str, ...],
    crosslinks: Optional[str],
    start: str,
    end: str,
) -> Links:
    """
    Collects links (see `collect_links`) from JSON serialized objects, keeping
    the latest: a worker process often analyzes several chunks of points of
    the same satellites in a row. (The links must not be changed.)
    """
    return collect_links(
        [Satellite.model_validate_json(satellite) for satellite in satellites],
        [GroundStation.model_validate_json(station) for station in stations],
        datetime.fromisoformat(start),
        datetime.fromisoformat(end),
        relays=[Relay.model_validate_json(relay) for relay in relays],
        crosslinks=(
            None if crosslinks is None else Crosslinks.model_validate_json(crosslinks)
        ),
    )


@functools.lru_cache(maxsize=1)
def _analyze_flow_cached(  # pylint: disable=too-many-arguments
    satellites: Tuple[str, ...],
    stations: Tuple[str, ...],
    relays: Tuple[str, ...],
    start: str,
    end: str,
    onboard_processing: float,
    model: str,
) -> FlowAnalysis:
    """
    Analyzes the flow of data of JSON serialized objects, keeping the latest (see
    `_collect_links_cached`), with those without each member as they are analyzed.
    """
    links = _collect_links_cached(satellites, stations, relays, None, start, end)
    flow = Flow.of(
        links.downlinks,
        [Satellite.model_validate_json(satellite) for satellite in satellites],
        [GroundStation.model_validate_json(station) for station in stations],
        [Relay.model_validate_json(relay) for relay in relays],
        datetime.fromisoformat(start),
        datetime.fromisoformat(end),
        delay=timedelta(seconds=onboard_processing),
        model=DataFlow.model_validate_json(model),
    )
    return FlowAnalysis(flow, flow.analyze())


def get_deliveries(latencies: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Gets the latencies of observations with the times their data are available
    (`downlinked`): after any processing on the ground.
    """
    return latencies.assign(downlinked=latencies["observed"] + latencies["latency"])


def leave_out(
    member: ValuedMember,
    observations: gpd.GeoDataFrame,
    links: Links,
    latencies: gpd.GeoDataFrame,
    compute: Callable[[gpd.GeoDataFrame, Links], gpd.GeoDataFrame],
) -> gpd.GeoDataFrame:
    """
    Gets the latencies of observations without a member of the design.

    Args:
        member (ValuedMember): The member.
        observations (geopandas.GeoDataFrame): The observations (each with an
            identifier, `row`).
        links (Links): The links of every member.
        latencies (geopandas.GeoDataFrame): The latencies of the observations
            with every member (with their `row`).
        compute (Callable): Computes the latencies of observations with links.

    Returns:
        geopandas.GeoDataFrame: The latencies.
    """
    downlinks, crosslinks = links
    if member.satellites:
        if crosslinks is None:
            return latencies[~latencies["satellite"].isin(member.satellites)]
        # (its satellites no longer carry the data of others)
        return compute(
            observations[~observations["satellite"].isin(member.satellites)],
            Links(
                downlinks[~downlinks["satellite"].isin(member.satellites)],
                crosslinks[
                    ~crosslinks["satellite"].isin(member.satellites)
                    & ~crosslinks["crosslink_satellite"].isin(member.satellites)
                ],
            ),
        )

    def through(frame: gpd.GeoDataFrame) -> pd.Series:
        if member.kind == MemberKind.relay:
            # (latencies of no observations name no relays)
            return (
                frame["relay"] == member.name
                if "relay" in frame
                else pd.Series(False, index=frame.index)
            )
        # (a relay may have a ground station of the same name)
        stations = frame["ground_station"] == member.name
        return stations & frame["relay"].isna() if "relay" in frame else stations

    # the data downlinked through others stay as they are, as each observation
    # has its earliest downlink
    changed = through(latencies)
    if not changed.any():
        return latencies
    return concat(
        [
            latencies[~changed],
            compute(
                observations[observations["row"].isin(latencies.loc[changed, "row"])],
                Links(downlinks[~through(downlinks)], crosslinks),
            ),
        ]
    )


def total_latency(
    outcomes: Iterable[Outcome],
    points: gpd.GeoDataFrame,
    start: datetime,
    end: datetime,
    settings: ValueSettings,
) -> List[Totals]:
    """
    Adds up the latency of points with every member and without each.

    Args:
        outcomes (Iterable[Outcome]): The latencies of observations with every
            member, then those without each (in order).
        points (geopandas.GeoDataFrame): The points.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        settings (ValueSettings): The settings.

    Returns:
        List[Dict[str, List[float]]]: The totals of each outcome.
    """

    def total(outcome: Outcome) -> Totals:
        latencies = outcome.latencies
        latencies = parse_latencies() if latencies.empty else latencies
        reduced = reduce_latencies(latencies, targets=points).reset_index(drop=True)
        latency = seconds(reduced["latency"])
        metrics = {"downlinked": np.isfinite(latency).astype(float), "latency": latency}
        if outcome.volume is not None:
            # (the same for every point, so that its mean is the volume)
            metrics["volume"] = np.full(len(reduced), outcome.volume)
        if settings.event_response is not None:
            reduced = compute_delivery_response(
                get_deliveries(latencies),
                reduced,
                start,
                end,
                settings.event_response.deadline,
            )
        return total_metrics(reduced, metrics, settings)

    return [total(outcome) for outcome in outcomes]


def count_routes(latencies: pd.DataFrame) -> dict:
    """
    Counts the observations whose data are downlinked, through relays, and by
    other satellites.

    Args:
        latencies (pandas.DataFrame): The latencies of observations (with the
            `relay` of each downlink, and its `hops`, if any).

    Returns:
        dict: The numbers of `observations`, those `downlinked`, `relayed`, and
            `crosslinked`, and the sum (`hops`) and maximum (`max_hops`) of
            their crosslinks.
    """
    downlinked = latencies[latencies["downlinked"].notna()]
    hops = (
        downlinked["hops"].astype(int) if "hops" in downlinked else pd.Series(dtype=int)
    )
    return {
        "observations": len(latencies),
        "downlinked": len(downlinked),
        "relayed": (
            int(downlinked["relay"].notna().sum()) if "relay" in downlinked else 0
        ),
        "crosslinked": int((hops > 0).sum()),
        "hops": int(hops.sum()),
        "max_hops": int(hops.max()) if len(hops) else 0,
    }


def summarize_routes(
    counts: List[dict], relays: bool, crosslinks: Optional[Timeline]
) -> Optional[DeliveryRoutes]:
    """
    Summarizes how data reach the ground.

    Args:
        counts (List[dict]): The counts of observations (see `count_routes`).
        relays (bool): `True`, if there are relays.
        crosslinks (Optional[Timeline]): The crosslinks, or `None` without
            crosslinks.

    Returns:
        Optional[DeliveryRoutes]: The summary, or `None` without relays or
            crosslinks.
    """
    if not relays and crosslinks is None:
        return None

    def total(key: str) -> int:
        return sum(count[key] for count in counts)

    def share(key: str) -> Optional[float]:
        return total(key) / total("downlinked") if total("downlinked") else None

    routes = DeliveryRoutes(
        observations=total("observations"), downlinked=total("downlinked")
    )
    if relays:
        routes.relayed = share("relayed")
    if crosslinks is not None:
        routes.crosslinked = share("crosslinked")
        routes.linked_pairs = len(set(zip(crosslinks.target, crosslinks.member)))
        if total("crosslinked"):
            routes.mean_hops = total("hops") / total("crosslinked")
            routes.max_hops = max(count["max_hops"] for count in counts)
    return routes


@app.task
def collect_latencies_task(  # pylint: disable=too-many-arguments,too-many-locals
    points: str,
    satellites: list,
    stations: list,
    start: str,
    end: str,
    during_contact: str,
    include_contacts: bool,
    *,
    relays: Optional[list] = None,
    crosslinks: Optional[str] = None,
    onboard_processing: float = 0,
    processing: float = 0,
    data_flow: Optional[str] = None,
    value: Optional[dict] = None,
) -> list:
    """
    Task to collect latencies of observations of a chunk of points by
    satellites: one, or, with crosslinks (as each may downlink the data of
    any other), with a data flow (as they share antennas), or to measure the
    value of members, all of them.

    Args:
        points (str): GeoJSON serialized points.
        satellites (list): List of JSON serialized :class:`tatc.schemas.Satellite` objects.
        stations (list): List of JSON serialized :class:`tatc.schemas.GroundStation` objects.
        start (str): ISO 8601 serialized start time.
        end (str): ISO 8601 serialized end time.
        during_contact (str): The downlink of observations during a contact.
        include_contacts (bool): `True`, to include contacts and crosslinks.
        relays (Optional[list]): List of JSON serialized :class:`tatc.schemas.Relay` objects.
        crosslinks (Optional[str]): JSON serialized
            :class:`tatc.schemas.Crosslinks` object, or `None` for none.
        onboard_processing (float): The time (seconds) from an observation
            until its data are ready to send.
        processing (float): The time (seconds) from a downlink until the data
            are available.
        data_flow (Optional[str]): JSON serialized :class:`tatc.schemas.DataFlow`
            options, or `None` for the timing of contacts alone.
        value (Optional[dict]): JSON serialized `ValueSettings` to measure
            the value of members, or `None`.

    Returns:
        list: Tagged (`lat`) GeoJSON serialized `latencies` of observations,
            their `routes` (see `count_routes`), and (if included) GeoJSON
            serialized `contacts` with ground stations and `relay_contacts`,
            the JSON serialized timeline of `crosslinks`, and those of `links`
            and `relay_links` with the `data_flow` summary; and, if
            measured, tagged (`value`) totals with every member and without
            each (see `total_latency`).
    """
    links = _collect_links_cached(
        tuple(satellites),
        tuple(stations),
        tuple(relays or []),
        crosslinks,
        start,
        end,
    )
    members = deserialize_members(satellites)
    period = (datetime.fromisoformat(start), datetime.fromisoformat(end))
    targets = from_geojson(points)
    observations = collect_observations(
        targets, members, *period, instrument_index=None
    )
    observations["row"] = np.arange(len(observations))
    settings = None if value is None else ValueSettings.model_validate(value)
    options = (
        Crosslinks()
        if crosslinks is None
        else Crosslinks.model_validate_json(crosslinks)
    )

    def compute(subset: gpd.GeoDataFrame, linked: Links) -> gpd.GeoDataFrame:
        return compute_latencies(
            subset,
            linked.downlinks,
            during_contact=during_contact,
            keep=["row"],
            onboard_processing=timedelta(seconds=onboard_processing),
            processing=timedelta(seconds=processing),
            crosslinks=linked.crosslinks,
            crosslink_time=options.crosslink_time,
            buffer_time=options.buffer_time,
        )

    analysis = None
    if data_flow is None:
        latencies = compute(observations, links)
    else:
        analysis = _analyze_flow_cached(
            tuple(satellites),
            tuple(stations),
            tuple(relays or []),
            start,
            end,
            onboard_processing,
            data_flow,
        )
        latencies = analysis.flow.find_latencies(
            analysis.result, observations, timedelta(seconds=processing)
        )

    def get_outcomes() -> Iterator[Outcome]:
        yield Outcome(latencies, analysis and get_volume(analysis.result))
        for member in settings.members:
            if analysis is None:
                yield Outcome(
                    leave_out(member, observations, links, latencies, compute)
                )
                continue
            result = analysis.without(member)
            yield Outcome(
                analysis.flow.find_latencies(
                    result, observations, timedelta(seconds=processing)
                ),
                get_volume(result),
            )

    data = {
        "latencies": to_geojson(
            empty_frame(LATENCY_COLUMNS)
            if latencies.empty
            else latencies[LATENCY_COLUMNS]
        ),
        "routes": count_routes(latencies),
    }
    if include_contacts:
        contacts = links.downlinks
        if relays:
            relayed = contacts["relay"].notna()
            data["relay_contacts"] = to_geojson(
                contacts.loc[relayed, RELAY_CONTACT_COLUMNS]
            )
            contacts = contacts[~relayed]
        data["contacts"] = to_geojson(contacts[CONTACT_COLUMNS])
        if links.crosslinks is not None:
            names = [member.name for member in members]
            data["crosslinks"] = build_timeline(
                links.crosslinks,
                period[0],
                names,
                names,
                target_column="crosslink_satellite",
            ).model_dump_json()
        if analysis is not None:
            flow, result = analysis.flow, analysis.result
            data["data_flow"] = flow.summarize(result).model_dump_json()
            data["links"] = flow.get_links(result, False).model_dump_json()
            if relays:
                data["relay_links"] = flow.get_links(result, True).model_dump_json()
    results = [tag("lat", data)]
    if settings is not None:
        totals = total_latency(get_outcomes(), targets, *period, settings)
        results.append(tag("value", totals))
    return results


@app.task
def collect_relay_track_task(satellite: str, display: dict, epoch: str) -> dict:
    """
    Task to collect the orbit track of a relay satellite to animate results.

    Args:
        satellite (str): JSON serialized :class:`tatc.schemas.Satellite` object.
        display (dict): JSON serialized `TimeGenerator` of the display times.
        epoch (str): ISO 8601 serialized reference time.

    Returns:
        dict: Tagged (`relay`) JSON serialized `MemberTrack` (without
            instruments).
    """
    relay = Satellite.model_validate_json(satellite)
    times = get_display_times(TimeGenerator.model_validate(display))
    track = build_member_track(
        [collect_orbit_track(relay, times, 0)], datetime.fromisoformat(epoch)
    )
    track.name = relay.name
    track.instruments = []
    return tag("relay", track.model_dump_json())


def compute_latency(  # pylint: disable=too-many-arguments
    latencies: gpd.GeoDataFrame,
    contacts: gpd.GeoDataFrame,
    points: gpd.GeoDataFrame,
    cells: gpd.GeoDataFrame,
    stations: List[GroundStation],
    epoch: datetime,
    end: datetime,
    members: List[str],
    weighting: Weighting,
    event_response: Optional[EventResponseOptions] = None,
) -> dict:
    """
    Reduces latencies of observations to statistics of points and cells,
    timelines of observations and contacts, and a summary over the points.

    Args:
        latencies (geopandas.GeoDataFrame): The latencies of observations.
        contacts (geopandas.GeoDataFrame): The downlink contacts.
        points (geopandas.GeoDataFrame): The points.
        cells (geopandas.GeoDataFrame): The cells.
        stations (List[tatc.schemas.GroundStation]): The ground stations.
        epoch (datetime.datetime): The reference time (the start of the
            analysis period).
        end (datetime.datetime): The end of the analysis period.
        members (List[str]): The member satellite names.
        weighting (Weighting): The weighting of points in the summary.
        event_response (Optional[EventResponseOptions]): Options to also
            assess the event response of points and cells, or `None`.

    Returns:
        dict: The `points`, `cells`, `timeline`, `contacts`, `stations`,
            `cell_targets`, and `summary`.
    """
    reduced = reduce_latencies(latencies, targets=points).reset_index(drop=True)
    gridded = grid_latencies(reduced, cells)
    cell_targets = get_cell_targets(reduced, cells)
    summary = summarize_latency(reduced, contacts, weighting)
    summary.stations = summarize_stations(
        contacts, [station.name for station in stations], epoch, end
    )
    if event_response is not None:
        deadline = event_response.deadline
        reduced = compute_delivery_response(
            get_deliveries(latencies), reduced, epoch, end, deadline
        )
        gridded = grid_response(reduced, gridded, cell_targets)
        summary.event_response = summarize_response(reduced, weighting, deadline)
    return {
        "points": json.loads(to_geojson(reduced)),
        "cells": json.loads(to_geojson(gridded)),
        "timeline": build_timeline(
            latencies,
            epoch,
            reduced["target_hash"].tolist(),
            members,
            start_column="observed",
            end_column="downlinked",
        ),
        "contacts": build_timeline(
            contacts,
            epoch,
            [station.name for station in stations],
            members,
            target_column="ground_station",
        ),
        "stations": stations,
        "cell_targets": cell_targets,
        "summary": summary,
    }


@app.task
def combine_latency_task(  # pylint: disable=too-many-arguments,too-many-locals
    results: list,
    points: str,
    cells: str,
    stations: list,
    start: str,
    end: str,
    colors: dict,
    weighting: str,
    event_response: Optional[dict] = None,
    relays: Optional[list] = None,
    value: Optional[dict] = None,
) -> str:
    """
    Task to combine latencies of observations into latency statistics.

    Args:
        results (list): Tagged results of parallel tasks.
        points (str): GeoJSON serialized points.
        cells (str): GeoJSON serialized cells.
        stations (list): List of JSON serialized :class:`tatc.schemas.GroundStation` objects.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.
        colors (dict): Display colors by member satellite name.
        weighting (str): The weighting of points in the summary (see
            `Weighting`).
        event_response (Optional[dict]): JSON serialized
            `EventResponseOptions`, or `None` to skip event response.
        relays (Optional[list]): List of JSON serialized :class:`tatc.schemas.Relay` objects.
        value (Optional[dict]): JSON serialized `ValueSettings` of the totals
            the parallel tasks give (tagged `value`), or `None` without them.

    Returns:
        str: JSON serialized `LatencyAnalysisResult`.
    """
    animation = combine_animation(results, start, colors)
    data = untag(results, "lat")
    latencies = concat(parse_latencies(d["latencies"]) for d in data)
    contacts = concat(
        from_geojson(d["contacts"], datetimes=["start", "end"], columns=CONTACT_COLUMNS)
        for d in data
        if "contacts" in d
    )
    result = LatencyAnalysisResult(
        **compute_latency(
            latencies,
            contacts,
            from_geojson(points),
            from_geojson(cells, columns=["cell_id", "geometry"]),
            [GroundStation.model_validate_json(station) for station in stations],
            animation.epoch,
            datetime.fromisoformat(end),
            animation.members,
            Weighting(weighting),
            (
                None
                if event_response is None
                else EventResponseOptions.model_validate(event_response)
            ),
        ),
        tracks=animation.tracks,
        colors=animation.colors,
        tatc_version=animation.tatc_version,
    )
    # with crosslinks or a data flow, one task gives those of every satellite
    given = {key: value for d in data for key, value in d.items()}
    for key in ("crosslinks", "links", "relay_links"):
        if key in given:
            setattr(result, key, Timeline.model_validate_json(given[key]))
    if "data_flow" in given:
        result.summary.data_flow = DataFlowSummary.model_validate_json(
            given["data_flow"]
        )
    if relays:
        relay_contacts = concat(
            from_geojson(
                d["relay_contacts"],
                datetimes=["start", "end"],
                columns=RELAY_CONTACT_COLUMNS,
            )
            for d in data
            if "relay_contacts" in d
        )
        relays = [Relay.model_validate_json(relay) for relay in relays]
        result.relay_contacts = build_timeline(
            relay_contacts,
            animation.epoch,
            [satellite.name for relay in relays for satellite in relay.satellites],
            animation.members,
            target_column="relay_satellite",
        )
        result.relay_tracks = OrbitTracks.model_validate(
            {
                "epoch": animation.epoch,
                "tracks": [json.loads(track) for track in untag(results, "relay")],
            }
        )
        result.summary.relays = summarize_stations(
            relay_contacts,
            [relay.name for relay in relays],
            animation.epoch,
            datetime.fromisoformat(end),
            by="relay",
        )
    result.summary.routes = summarize_routes(
        [d["routes"] for d in data], bool(relays), result.crosslinks
    )
    if value is not None:
        result.summary.member_value = summarize_member_value(
            untag(results, "value"), ValueSettings.model_validate(value)
        )
    return to_response_json(result)
