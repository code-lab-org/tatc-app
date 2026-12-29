"""
Router specifications for tasking analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging
from datetime import timedelta
from typing import List, Union

import geopandas as gpd
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from shapely.geometry import Point

from .. import limits
from ..analysis.endpoints import (
    add_result_routes,
    dump_valued_members,
    enqueue_analysis,
    serialize_members,
)
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..cesium.czml import link_packets, site_packets
from ..cesium.primitives import interval, rgba
from ..generation.schemas import PointGenerator
from ..generation.utils import resolve_points
from ..utils.serialization import pack_frame
from .schemas import (
    ImagingRequest,
    RequestStatus,
    TaskingAnalysisRequest,
    TaskingAnalysisResult,
)
from .tasks import collect_opportunities_task, schedule_tasks_task

logger = logging.getLogger(__name__)

router = APIRouter()

# colors of requests that wait for their image, that are imaged, and that never
# are (told apart with any color vision)
WAITING_COLOR = "#ffd166"
IMAGED_COLOR = "#3a9bdc"
MISSED_COLOR = "#d1495b"
STATION_COLOR = "#c9b8ff"

# the most requests to label with their names
MAX_LABELS = 50

# the least time (seconds) to show the line of sight of an image: as images last
# seconds, they would otherwise pass unseen at the speed of the animation
MIN_LINK_DURATION = 60


def resolve_requests(
    requests: Union[List[ImagingRequest], PointGenerator],
) -> gpd.GeoDataFrame:
    """
    Resolves the requests for images: those listed (which may repeat a place, to
    image it again), or one of each point of a grid.

    Args:
        requests (Union[List[ImagingRequest], PointGenerator]): The requests.

    Returns:
        geopandas.GeoDataFrame: The requests, with columns `name`, `priority`,
            `onset`, `expires`, `dwell`, and `geometry`.
    """
    if isinstance(requests, PointGenerator):
        # (points of a region across the antimeridian may have longitudes past it)
        geometry = [
            Point(p.x - 360 * ((p.x > 180) - (p.x < -180)), p.y)
            for p in resolve_points(requests).geometry
        ]
        requests = [ImagingRequest(latitude=p.y, longitude=p.x) for p in geometry]
    else:
        geometry = [Point(r.longitude, r.latitude, r.elevation) for r in requests]
    return gpd.GeoDataFrame(
        {
            "name": [r.name or f"Request {i}" for i, r in enumerate(requests)],
            "priority": [r.priority for r in requests],
            **{
                key: pd.to_datetime(
                    pd.Series([getattr(r, key) for r in requests], dtype=object),
                    utc=True,
                )
                for key in ("onset", "expires")
            },
            "dwell": pd.to_timedelta(
                pd.Series([r.dwell for r in requests], dtype=object)
            ),
        },
        geometry=geometry,
        crs="EPSG:4326",
    )


def check_requests(request: TaskingAnalysisRequest, count: int) -> None:
    """
    Checks the number of requests, and of the opportunities to schedule, which
    grow with the number of requests and satellites and the period.

    Raises:
        ValueError: if there are none, or too many.
    """
    if count == 0:
        raise ValueError("No points of the grid are in the region.")
    if count > limits.MAX_TASKING_REQUESTS:
        raise ValueError(
            f"Too many requests: {count:,} (at most {limits.MAX_TASKING_REQUESTS:,}). "
            "Increase the distance between points, or choose a smaller region."
        )
    days = (request.end - request.start) / timedelta(days=1)
    # (the value of each member takes a schedule without it)
    valued = len(request.get_valued_members())
    load = count * len(request.get_members()) * days * (1 + valued)
    if load > limits.MAX_TASKING_LOAD:
        raise ValueError(
            f"Too much to schedule: {load:,.0f} requests times satellites times days"
            + (f" in {1 + valued} schedules" if valued else "")
            + f" (at most {limits.MAX_TASKING_LOAD:,}). Use fewer requests or "
            "satellites, or a shorter period"
            + (
                ", or do not measure the value of each member (or only that of "
                "whole constellations)."
                if valued
                else "."
            )
        )


@router.post("/tasking", response_model=CeleryTask)
def enqueue_tasking_analysis(
    request: TaskingAnalysisRequest, slot: TaskSlot = Depends(analysis_slot)
):
    """
    Endpoint to enqueue a task to schedule the images of requested targets by
    agile satellites, whose opportunities are found in parallel by satellite.

    Args:
        request (TaskingAnalysisRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Raises:
        HTTPException: (422) if there are no requests, or too many.

    Returns:
        CeleryTask: Queued task.
    """
    try:
        requests = resolve_requests(request.requests)
        check_requests(request, len(requests))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    requests_json = pack_frame(requests)
    members = request.get_members()
    satellites = serialize_members(members)
    stations = [station.model_dump_json() for station in request.stations]
    start, end = request.start.isoformat(), request.end.isoformat()
    command_delay = request.command_delay.total_seconds()
    return enqueue_analysis(
        request,
        members,
        [
            collect_opportunities_task.s(
                requests_json, satellite, stations, start, end, command_delay
            )
            for satellite in satellites
        ],
        schedule_tasks_task.s(
            requests_json,
            satellites,
            start,
            end,
            request.agility.model_dump_json(),
            request.dwell.total_seconds(),
            request.order,
            request.max_images_per_orbit,
            stations,
            command_delay,
            request.get_member_colors(),
            dump_valued_members(request),
        ),
        slot,
    )


def _tasking_packets(result: TaskingAnalysisResult) -> List[dict]:
    """
    Builds the CZML packets of the requests of a tasking analysis, which change
    color once imaged, and of the lines of sight of images, with any ground
    stations and their contacts.
    """
    epoch = result.tracks.epoch
    end = epoch + timedelta(seconds=result.summary.duration)
    imaged = {image.request: image.start for image in result.images}
    packets = []
    for i, feature in enumerate(result.requests.features):
        status = feature.properties["status"]
        [packet] = site_packets(
            "tgt",
            [
                (
                    str(i),
                    feature.properties["name"],
                    feature.geometry.coordinates[0],
                    feature.geometry.coordinates[1],
                )
            ],
            color=(
                WAITING_COLOR if status == RequestStatus.imaged.value else MISSED_COLOR
            ),
            pixel_size=8,
            label=len(result.requests.features) <= MAX_LABELS,
        )
        if i in imaged:
            packet["point"]["color"] = [
                {
                    "interval": interval(epoch, imaged[i]),
                    "rgba": rgba(WAITING_COLOR),
                },
                {"interval": interval(imaged[i], end), "rgba": rgba(IMAGED_COLOR)},
            ]
        packets.append(packet)
    packets += link_packets(
        result.timeline, "tgt", result.colors, min_duration=MIN_LINK_DURATION
    )
    if result.contacts is not None:
        packets += site_packets(
            "gs",
            [(s.name, s.name, s.longitude, s.latitude) for s in result.stations],
            color=STATION_COLOR,
            pixel_size=9,
            label=True,
        ) + link_packets(result.contacts, "gs", result.colors, width=1)
    return packets


add_result_routes(
    router,
    "tasking",
    TaskingAnalysisResult,
    "Tasking analysis",
    logger,
    czml_description="its member satellites, the requests, which change color once "
    "imaged, the lines of sight of images, and any ground stations and contacts",
    czml_packets=_tasking_packets,
)
