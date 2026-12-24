"""
Router specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging
from typing import List

from fastapi import APIRouter, Depends

from ..analysis.endpoints import (
    add_result_routes,
    chunk,
    dump_value_settings,
    enqueue_analysis,
    serialize_members,
)
from ..analysis.summary import get_weighting
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..cesium.czml import link_packets, satellite_packets, site_packets
from ..generation.utils import resolve_cells, resolve_points
from ..utils.serialization import to_geojson
from .schemas import LatencyAnalysisRequest, LatencyAnalysisResult
from .tasks import (
    collect_latencies_task,
    collect_relay_track_task,
    combine_latency_task,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# maximum number of pairs of satellites whose crosslinks are drawn (each pair is
# an entity, and the lines of more are hard to tell apart)
MAX_DRAWN_PAIRS = 300

RELAY_COLOR = "#c9b8ff"


@router.post("/latency", response_model=CeleryTask)
def enqueue_latency_analysis(
    request: LatencyAnalysisRequest, slot: TaskSlot = Depends(analysis_slot)
):
    """
    Endpoint to enqueue a task to perform latency analysis, in parallel by
    member satellite and chunk of points (or by chunk of points with crosslinks,
    as any satellite may downlink the data of another, with a data flow, as they
    share antennas, or to measure the value of members, by the statistics of
    points).

    Args:
        request (LatencyAnalysisRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Returns:
        CeleryTask: Queued task.
    """
    members = request.get_members()
    points = resolve_points(request.points)
    cells = resolve_cells(request.cells)
    stations = [station.model_dump_json() for station in request.stations]
    relays = [relay.model_dump_json() for relay in request.relays]
    crosslinks = request.get_crosslinks()
    data_flow = request.get_data_flow()
    serialized = serialize_members(members)
    value = dump_value_settings(request)
    together = any(option is not None for option in (crosslinks, data_flow, value))
    groups = [serialized] if together else [[member] for member in serialized]
    chunks = [to_geojson(points_chunk) for points_chunk in chunk(points)]
    display = request.get_display().model_dump(mode="json")
    return enqueue_analysis(
        request,
        members,
        [
            collect_latencies_task.s(
                points_chunk,
                group,
                stations,
                request.start.isoformat(),
                request.end.isoformat(),
                request.during_contact,
                i == 0,
                relays=relays,
                crosslinks=None if crosslinks is None else crosslinks.model_dump_json(),
                onboard_processing=request.onboard_processing.total_seconds(),
                processing=request.processing.total_seconds(),
                data_flow=None if data_flow is None else data_flow.model_dump_json(),
                value=value,
            )
            for group in groups
            for i, points_chunk in enumerate(chunks)
        ]
        + [
            collect_relay_track_task.s(
                satellite.model_dump_json(), display, request.start.isoformat()
            )
            for relay in request.relays
            for satellite in relay.satellites
        ],
        combine_latency_task.s(
            to_geojson(points),
            to_geojson(cells),
            stations,
            request.start.isoformat(),
            request.end.isoformat(),
            request.get_member_colors(),
            get_weighting(request.points).value,
            event_response=(
                None
                if request.event_response is None
                else request.event_response.model_dump(mode="json")
            ),
            relays=relays,
            value=value,
        ),
        slot,
    )


def _latency_packets(result: LatencyAnalysisResult) -> List[dict]:
    """
    Builds the CZML packets of the ground stations and relay satellites of a
    latency analysis, of their contacts (or of the links taken, with a data
    flow), and of crosslinks (of at most `MAX_DRAWN_PAIRS` pairs of satellites).
    """
    packets = site_packets(
        "gs",
        [(s.name, s.name, s.longitude, s.latitude) for s in result.stations],
        color="#ffd166",
        pixel_size=9,
        label=True,
    ) + link_packets(result.links or result.contacts, "gs", result.colors)
    if result.relay_tracks is not None:
        colors = {track.name: RELAY_COLOR for track in result.relay_tracks.tracks}
        packets += satellite_packets(
            result.relay_tracks, colors, path=False, footprint=False, prefix="relay"
        )
    if result.relay_contacts is not None:
        packets += link_packets(
            result.relay_links or result.relay_contacts, "relay", result.colors
        )
    if result.crosslinks is not None:
        pairs = set(zip(result.crosslinks.target, result.crosslinks.member))
        if len(pairs) <= MAX_DRAWN_PAIRS:
            packets += link_packets(result.crosslinks, "sat", result.colors, width=1.5)
    return packets


add_result_routes(
    router,
    "latency",
    LatencyAnalysisResult,
    "Latency analysis",
    logger,
    czml_description="its member satellites, ground stations, relays, contacts, "
    "and crosslinks "
    "(clients animate its points and cells from the observation timeline)",
    czml_packets=_latency_packets,
)
