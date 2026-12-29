"""
Task specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import functools
import json
from datetime import datetime, timedelta
from typing import Callable, Iterable, Iterator, List, NamedTuple, Optional, Tuple, Type

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import AwareDatetime, BaseModel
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

from ..analysis.metrics import MemberKind
from ..analysis.response import compute_delivery_response, grid_response
from ..analysis.schemas import ValuedMember, get_display_times
from ..analysis.settings import PointsSettings
from ..analysis.summary import seconds, summarize_response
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
    pack_frame,
    to_geojson,
    to_response_json,
    unpack_frame,
)
from ..worker import app
from .flow import Flow, FlowAnalysis, get_volume
from .schemas import LatencyAnalysisResult
from .summary import (
    DataFlowSummary,
    DeliveryRoutes,
    summarize_latency,
    summarize_stations,
)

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


def empty_latencies() -> gpd.GeoDataFrame:
    """
    Creates an empty data frame of the latencies of observations, with the types of
    its columns.
    """
    return empty_frame(LATENCY_COLUMNS, ["observed", "downlinked"], ["latency"])


def concat_contacts(
    parts: List[dict], key: str, columns: List[str]
) -> gpd.GeoDataFrame:
    """
    Concatenates the contacts that parallel tasks give by a key, if any.
    """
    empty = empty_frame(columns, ["start", "end"])
    return concat(unpack_frame(part[key], empty) for part in parts if key in part)


class LinkSettings(BaseModel):
    """
    Settings of a latency analysis on which the links of satellites depend.
    """

    start: AwareDatetime
    end: AwareDatetime
    stations: List[GroundStation]
    relays: List[Relay]
    crosslinks: Optional[Crosslinks] = None


class FlowSettings(LinkSettings):
    """
    Settings of a latency analysis on which the flow of data depends.
    """

    # (`None` for the timing of contacts alone)
    data_flow: Optional[DataFlow] = None
    onboard_processing: timedelta


class LatencySettings(FlowSettings, PointsSettings):
    """
    Settings of a latency analysis.
    """

    processing: timedelta
    during_contact: str


def collect_links(satellites: List[Satellite], settings: LinkSettings) -> Links:
    """
    Collects the links of satellites with ground stations, relays, and each
    other.

    Args:
        satellites (List[tatc.schemas.Satellite]): The satellites.
        settings (LinkSettings): The ground stations, and any relays and
            crosslinks between the satellites, over the analysis period.

    Returns:
        Links: The links.
    """
    period = (settings.start, settings.end)
    crosslinks = settings.crosslinks
    frames = []
    if settings.stations:
        downlinks = collect_downlinks(settings.stations, satellites, *period)
        if settings.relays:
            downlinks = downlinks.assign(relay=None, relay_satellite=None)
        frames.append(downlinks)
    if settings.relays:
        frames.append(collect_relay_contacts(settings.relays, satellites, *period))
    found = None
    if crosslinks is not None:
        indices = {satellite.name: i for i, satellite in enumerate(satellites)}
        found = collect_crosslinks(
            satellites,
            *period,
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


def _dump_part(settings: LinkSettings, part: Type[LinkSettings]) -> str:
    """
    Serializes the part of settings that a cached result depends on, so analyses
    that differ only in others share it.
    """
    return settings.model_dump_json(include=set(part.model_fields))


@functools.lru_cache(maxsize=2)
def _collect_links_cached(satellites: Tuple[str, ...], settings: str) -> Links:
    """
    Collects links (see `collect_links`) from JSON serialized satellites and
    `LinkSettings`, keeping the latest: a worker process often analyzes several
    chunks of points of the same satellites in a row. (The links must not be
    changed.)
    """
    return collect_links(
        deserialize_members(satellites), LinkSettings.model_validate_json(settings)
    )


@functools.lru_cache(maxsize=1)
def _analyze_flow_cached(satellites: Tuple[str, ...], settings: str) -> FlowAnalysis:
    """
    Analyzes the flow of data from JSON serialized satellites and `FlowSettings`,
    keeping the latest (see `_collect_links_cached`), with those without each
    member as they are analyzed.
    """
    options = FlowSettings.model_validate_json(settings)
    links = _collect_links_cached(satellites, _dump_part(options, LinkSettings))
    flow = Flow.of(
        links.downlinks,
        deserialize_members(satellites),
        options.stations,
        options.relays,
        options.start,
        options.end,
        delay=options.onboard_processing,
        model=options.data_flow,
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
        latencies = empty_latencies() if latencies.empty else latencies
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
def collect_latencies_task(
    points: str, satellites: list, settings: dict, include_contacts: bool
) -> list:
    """
    Task to collect latencies of observations of a chunk of points by
    satellites: one, or, with crosslinks (as each may downlink the data of
    any other), with a data flow (as they share antennas), or to measure the
    value of members, all of them.

    Args:
        points (str): Packed points.
        satellites (list): List of JSON serialized :class:`tatc.schemas.Satellite` objects.
        settings (dict): JSON serialized `LatencySettings`.
        include_contacts (bool): `True`, to include contacts and crosslinks.

    Returns:
        list: Tagged (`lat`) packed `latencies` of observations,
            their `routes` (see `count_routes`), and (if included) packed
            `contacts` with ground stations and `relay_contacts`,
            the JSON serialized timeline of `crosslinks`, and those of `links`
            and `relay_links` with the `data_flow` summary; and, if
            measured, tagged (`value`) totals with every member and without
            each (see `total_latency`).
    """
    options = LatencySettings.model_validate(settings)
    links = _collect_links_cached(tuple(satellites), _dump_part(options, LinkSettings))
    members = deserialize_members(satellites)
    targets = unpack_frame(points)
    observations = collect_observations(
        targets, members, *options.period, instrument_index=None
    )
    observations["row"] = np.arange(len(observations))
    crosslinks = options.crosslinks or Crosslinks()

    def compute(subset: gpd.GeoDataFrame, linked: Links) -> gpd.GeoDataFrame:
        return compute_latencies(
            subset,
            linked.downlinks,
            during_contact=options.during_contact,
            keep=["row"],
            onboard_processing=options.onboard_processing,
            processing=options.processing,
            crosslinks=linked.crosslinks,
            crosslink_time=crosslinks.crosslink_time,
            buffer_time=crosslinks.buffer_time,
        )

    analysis = None
    if options.data_flow is None:
        latencies = compute(observations, links)
    else:
        analysis = _analyze_flow_cached(
            tuple(satellites), _dump_part(options, FlowSettings)
        )
        latencies = analysis.flow.find_latencies(
            analysis.result, observations, options.processing
        )

    def get_outcomes() -> Iterator[Outcome]:
        yield Outcome(latencies, analysis and get_volume(analysis.result))
        for member in options.value.members:
            if analysis is None:
                yield Outcome(
                    leave_out(member, observations, links, latencies, compute)
                )
                continue
            result = analysis.without(member)
            yield Outcome(
                analysis.flow.find_latencies(result, observations, options.processing),
                get_volume(result),
            )

    data = {
        "latencies": pack_frame(
            empty_latencies() if latencies.empty else latencies[LATENCY_COLUMNS]
        ),
        "routes": count_routes(latencies),
    }
    if include_contacts:
        contacts = links.downlinks
        if options.relays:
            relayed = contacts["relay"].notna()
            data["relay_contacts"] = pack_frame(
                contacts.loc[relayed, RELAY_CONTACT_COLUMNS]
            )
            contacts = contacts[~relayed]
        data["contacts"] = pack_frame(contacts[CONTACT_COLUMNS])
        if links.crosslinks is not None:
            names = [member.name for member in members]
            data["crosslinks"] = build_timeline(
                links.crosslinks,
                options.start,
                names,
                names,
                target_column="crosslink_satellite",
            ).model_dump_json()
        if analysis is not None:
            flow, result = analysis.flow, analysis.result
            data["data_flow"] = flow.summarize(result).model_dump_json()
            data["links"] = flow.get_links(result, False).model_dump_json()
            if options.relays:
                data["relay_links"] = flow.get_links(result, True).model_dump_json()
    results = [tag("lat", data)]
    if options.value is not None:
        totals = total_latency(get_outcomes(), targets, *options.period, options.value)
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


def compute_latency(
    latencies: gpd.GeoDataFrame,
    contacts: gpd.GeoDataFrame,
    points: gpd.GeoDataFrame,
    cells: gpd.GeoDataFrame,
    members: List[str],
    settings: LatencySettings,
) -> dict:
    """
    Reduces latencies of observations to statistics of points and cells,
    timelines of observations and contacts, and a summary over the points.

    Args:
        latencies (geopandas.GeoDataFrame): The latencies of observations.
        contacts (geopandas.GeoDataFrame): The downlink contacts.
        points (geopandas.GeoDataFrame): The points.
        cells (geopandas.GeoDataFrame): The cells.
        members (List[str]): The member satellite names.
        settings (LatencySettings): The settings.

    Returns:
        dict: The `points`, `cells`, `timeline`, `contacts`, `stations`,
            `cell_targets`, and `summary`.
    """
    epoch, end = settings.period
    stations, weighting = settings.stations, settings.weighting
    reduced = reduce_latencies(latencies, targets=points).reset_index(drop=True)
    gridded = grid_latencies(reduced, cells)
    cell_targets = get_cell_targets(reduced, cells)
    summary = summarize_latency(reduced, contacts, weighting)
    summary.stations = summarize_stations(
        contacts, [station.name for station in stations], epoch, end
    )
    if settings.event_response is not None:
        deadline = settings.event_response.deadline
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
def combine_latency_task(results: list, points: str, cells: str, settings: dict) -> str:
    """
    Task to combine latencies of observations into latency statistics.

    Args:
        results (list): Tagged results of parallel tasks.
        points (str): Packed points.
        cells (str): Packed cells.
        settings (dict): JSON serialized `LatencySettings`.

    Returns:
        str: JSON serialized `LatencyAnalysisResult`.
    """
    options = LatencySettings.model_validate(settings)
    animation = combine_animation(results, options)
    data = untag(results, "lat")
    result = LatencyAnalysisResult(
        **compute_latency(
            concat(unpack_frame(d["latencies"], empty_latencies()) for d in data),
            concat_contacts(data, "contacts", CONTACT_COLUMNS),
            unpack_frame(points),
            unpack_frame(cells, empty_frame(["cell_id"])),
            animation.members,
            options,
        ),
        **animation.fields,
    )
    # with crosslinks or a data flow, one task gives those of every satellite
    given = {key: part for d in data for key, part in d.items()}
    for key in ("crosslinks", "links", "relay_links"):
        if key in given:
            setattr(result, key, Timeline.model_validate_json(given[key]))
    if "data_flow" in given:
        result.summary.data_flow = DataFlowSummary.model_validate_json(
            given["data_flow"]
        )
    relays = options.relays
    if relays:
        relay_contacts = concat_contacts(data, "relay_contacts", RELAY_CONTACT_COLUMNS)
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
            *options.period,
            by="relay",
        )
    result.summary.routes = summarize_routes(
        [d["routes"] for d in data], bool(relays), result.crosslinks
    )
    if options.value is not None:
        result.summary.member_value = summarize_member_value(
            untag(results, "value"), options.value
        )
    return to_response_json(result)
