"""
Router specifications for matchup analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging
from datetime import timedelta
from typing import List

import numpy as np
from fastapi import APIRouter, Depends, HTTPException

from .. import limits
from ..analysis.endpoints import (
    add_result_routes,
    chunk,
    dump_valued_members,
    enqueue_analysis,
    serialize_members,
)
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..cesium.primitives import interval, iso, label_graphics, rgba, solid
from ..utils.serialization import pack_frame
from .platforms import Platforms, get_trajectory, resolve_platforms
from .schemas import (
    FlightPath,
    MatchupAnalysisRequest,
    MatchupAnalysisResult,
    PlatformKind,
)
from .tasks import (
    collect_flight_matchups_task,
    collect_radar_matchups_task,
    collect_site_matchups_task,
    combine_matchups_task,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# color of flights
FLIGHT_COLOR = "#ffd166"

# number of radars, and of satellites with a flight, that a task analyzes
RADAR_CHUNK_SIZE = 25
SATELLITE_CHUNK_SIZE = 20


def check_platforms(request: MatchupAnalysisRequest, platforms: Platforms) -> None:
    """
    Checks there are platforms to match (within limits), and that flights end
    within the analysis period.

    Raises:
        ValueError: if there are none, or too many, or a flight ends too late.
    """
    radars = int((platforms.points["kind"] == PlatformKind.radar.value).sum())
    sites = len(platforms.points) - radars
    if sites + radars + len(request.flights) == 0:
        raise ValueError("No stations of the networks are in the region.")
    if sites > limits.MAX_MATCHUP_SITES:
        raise ValueError(
            f"Too many sites: {sites:,} (at most {limits.MAX_MATCHUP_SITES:,}). "
            "Choose fewer networks, or a smaller region."
        )
    days = (request.end - request.start) / timedelta(days=1)
    load = radars * len(request.get_members()) * days
    if load > limits.MAX_MATCHUP_RADAR_LOAD:
        raise ValueError(
            f"Too much to analyze: {load:,.0f} radars times satellites times days "
            f"(at most {limits.MAX_MATCHUP_RADAR_LOAD:,}). Use a smaller region, "
            "fewer satellites, or a shorter period."
        )
    for flight in request.flights:
        try:
            end = get_trajectory(flight).time[-1]
        except OverflowError as error:
            raise ValueError(
                f"The flight {flight.name} must end within the analysis period: it "
                "is too slow."
            ) from error
        if end > request.end:
            raise ValueError(
                f"The flight {flight.name} must end within the analysis period: it "
                f"takes {(end - flight.start) / timedelta(hours=1):.1f} hours."
            )


@router.post("/matchups", response_model=CeleryTask)
def enqueue_matchup_analysis(
    request: MatchupAnalysisRequest, slot: TaskSlot = Depends(analysis_slot)
):
    """
    Endpoint to enqueue a task to find the matchups of satellites with surface
    stations, weather radars, and aircraft, in parallel by chunks of stations, by
    satellite and radars, and by flight.

    Args:
        request (MatchupAnalysisRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Raises:
        HTTPException: (422) if a network is not valid, or there are no
            platforms or too many.

    Returns:
        CeleryTask: Queued task.
    """
    try:
        platforms = resolve_platforms(request)
        check_platforms(request, platforms)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    members = request.get_members()
    satellites = serialize_members(members)
    flights = [flight.model_dump_json() for flight in request.flights]
    start, end = request.start.isoformat(), request.end.isoformat()
    max_difference = request.max_time_difference.total_seconds()
    sites = platforms.points[platforms.points["kind"] == PlatformKind.site.value]
    sites = sites.assign(platform=sites.index)[["platform", "geometry"]]
    tasks = (
        [
            collect_site_matchups_task.s(pack_frame(part), satellites, start, end)
            for part in chunk(sites)
        ]
        + [
            collect_radar_matchups_task.s(pack_frame(part), satellite, start, end)
            for part in chunk(platforms.coverage, RADAR_CHUNK_SIZE)
            for satellite in satellites
        ]
        + [
            collect_flight_matchups_task.s(
                i,
                flight,
                satellites[first : first + SATELLITE_CHUNK_SIZE],
                start,
                end,
                max_difference,
            )
            for i, flight in enumerate(flights)
            for first in range(0, len(satellites), SATELLITE_CHUNK_SIZE)
        ]
    )
    return enqueue_analysis(
        request,
        members,
        tasks,
        combine_matchups_task.s(
            pack_frame(platforms.points),
            pack_frame(platforms.coverage),
            [list(group) for group in platforms.groups],
            flights,
            start,
            end,
            max_difference,
            request.get_member_colors(),
            dump_valued_members(request),
        ),
        slot,
    )


def _cut_path(positions: List[float], first: float, last: float) -> List[float]:
    """
    Cuts the part of a path between two times.

    Args:
        positions (List[float]): The path (see `FlightPath`).
        first (float): The time of the start of the part.
        last (float): The time of its end.

    Returns:
        List[float]: The longitude, latitude, and altitude of each of its places,
            with longitudes beyond 180 degrees if it crosses the antimeridian.
    """
    path = np.reshape(positions, (-1, 4))
    times = path[:, 0]
    within = times[(times > first) & (times < last)]
    cut = np.concatenate([[first], within, [last]])
    places = [np.unwrap(path[:, 1], period=360), path[:, 2], path[:, 3]]
    part = np.column_stack([np.interp(cut, times, values) for values in places])
    return part.round(5).ravel().tolist()


def _flight_packets(
    index: int, flight: FlightPath, result: MatchupAnalysisResult
) -> List[dict]:
    """
    Builds the CZML packets of a flight: its path, the aircraft, and the parts of
    the path in common with satellites (in the color of each), once the satellite
    begins to observe them and the aircraft is there.
    """
    epoch = result.tracks.epoch
    end = epoch + timedelta(seconds=result.summary.duration)
    positions = flight.positions
    line = [value for i, value in enumerate(positions) if i % 4 > 0]
    packets = [
        {
            "id": f"flight/{index}/path",
            "name": f"{flight.name} path",
            "polyline": {
                "positions": {"cartographicDegrees": line},
                "width": 1.5,
                "material": solid(FLIGHT_COLOR, 160),
            },
        },
        {
            "id": f"flight/{index}",
            "name": flight.name,
            "availability": interval(flight.start, flight.end),
            "position": {"epoch": iso(epoch), "cartographicDegrees": positions},
            "point": {
                "pixelSize": 9,
                "color": {"rgba": rgba(FLIGHT_COLOR)},
                "outlineColor": {"rgba": [0, 0, 0, 255]},
                "outlineWidth": 1,
            },
            "label": label_graphics(flight.name, FLIGHT_COLOR),
        },
    ]
    parts = [
        (f"{j}/{k}", matchup, first, last)
        for j, matchup in enumerate(flight.matchups)
        for k, (first, last) in enumerate(matchup.parts)
    ]
    for label, matchup, first, last in parts:
        shown = max(matchup.start, epoch + timedelta(seconds=first))
        if shown >= end:
            continue
        packets.append(
            {
                "id": f"flight/{index}/matchup/{label}",
                "name": f"{flight.name} and {matchup.satellite} in common",
                "availability": interval(shown, end),
                "polyline": {
                    "positions": {
                        "cartographicDegrees": _cut_path(positions, first, last)
                    },
                    "width": 6,
                    "material": solid(result.colors[matchup.satellite], 200),
                },
            }
        )
    return packets


add_result_routes(
    router,
    "matchups",
    MatchupAnalysisResult,
    "Matchup analysis",
    logger,
    czml_description="its member satellites and any flights, with the parts of "
    "their paths that satellites observe (clients animate sites and radars from the "
    "timeline of matchups)",
    czml_packets=lambda result: [
        packet
        for i, flight in enumerate(result.flights)
        for packet in _flight_packets(i, flight, result)
    ],
)
