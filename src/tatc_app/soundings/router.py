"""
Router specifications for analyses of soundings.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging
import math
from datetime import datetime, timedelta
from typing import Iterator, List, NamedTuple, Tuple

from fastapi import APIRouter, Depends, HTTPException
from tatc.catalog import get_transmitters
from tatc.constants import EARTH_MEAN_RADIUS
from tatc.schemas import LimbSounder, OccultationReceiver, Satellite

from .. import limits
from ..analysis.endpoints import (
    add_result_routes,
    dump_value_settings,
    enqueue_analysis,
)
from ..analysis.summary import get_weighting
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..generation.utils import resolve_cells, resolve_points
from ..satellites import is_sounder
from ..utils.serialization import to_geojson
from .schemas import SoundingAnalysisRequest, SoundingAnalysisResult, SoundingSource
from .tasks import collect_soundings_task, combine_soundings_task

logger = logging.getLogger(__name__)

router = APIRouter()

# duration of the window of each parallel task (at most, of the cycles of a limb
# sounder and the steps of reflections)
WINDOW = timedelta(days=1)

# typical number of occultations of each navigation satellite that a receiver in
# low Earth orbit sees each day, to estimate the number of soundings
DAILY_OCCULTATIONS = 24


class SounderPlan(NamedTuple):
    """
    How to collect the soundings of an instrument of a satellite: the unit of
    time of which its windows are whole numbers, and about how many soundings
    it has.
    """

    satellite: Satellite
    index: int
    unit: timedelta
    soundings: float


def _count_transmitters(satellite: Satellite, index: int, epoch: datetime) -> int:
    """
    Counts the navigation satellites that an instrument tracks.

    Raises:
        ValueError: if it names no constellations, or unknown ones.
    """
    instrument = satellite.instruments[index]
    name = f"'{instrument.name}' of '{satellite.name}'"
    if not instrument.constellations:
        raise ValueError(
            f"{name} tracks no constellations: name those whose signals it "
            "receives, such as gps or galileo."
        )
    try:
        return len(get_transmitters(instrument.constellations, epoch=epoch))
    except (KeyError, ValueError) as error:
        raise ValueError(
            f"{name} tracks a constellation that is not a navigation system of "
            f"the TAT-C catalog: {', '.join(instrument.constellations)}."
        ) from error


def plan_soundings(request: SoundingAnalysisRequest) -> List[SounderPlan]:
    """
    Plans how to collect the soundings of a request.

    Args:
        request (SoundingAnalysisRequest): The request.

    Raises:
        ValueError: if an instrument tracks no known constellations, or there are
            too many soundings.

    Returns:
        List[SounderPlan]: The plan of each instrument of the members.
    """
    duration = request.end - request.start
    transmitters: dict = {}
    plans = []
    for satellite in request.get_members():
        for index, instrument in enumerate(satellite.instruments):
            if not is_sounder(instrument):
                continue
            if isinstance(instrument, LimbSounder):
                unit = instrument.get_cycle_period()
                count = duration / unit * len(instrument.get_scans())
            else:
                key = tuple(sorted(instrument.constellations))
                if key not in transmitters:
                    transmitters[key] = _count_transmitters(
                        satellite, index, request.start
                    )
                if isinstance(instrument, OccultationReceiver):
                    unit = WINDOW
                    count = duration / WINDOW * transmitters[key] * DAILY_OCCULTATIONS
                else:
                    unit = request.reflection_step
                    count = (
                        duration
                        / unit
                        * min(instrument.max_reflections or math.inf, transmitters[key])
                    )
            plans.append(SounderPlan(satellite, index, unit, count))
    total = sum(plan.soundings for plan in plans)
    if total > limits.MAX_SOUNDINGS:
        raise ValueError(
            f"Too many soundings: about {total:,.0f} (at most "
            f"{limits.MAX_SOUNDINGS:,}). Analyze a shorter period or fewer "
            "satellites, or sample reflections with a longer step."
        )
    return plans


def check_observations(plans: List[SounderPlan], points: int, radius: float) -> None:
    """
    Checks the number of observations of points by soundings, about their number
    times the share of the globe within the radius of each, is within limits.

    Raises:
        ValueError: if there are too many.
    """
    share = (1 - math.cos(radius / EARTH_MEAN_RADIUS)) / 2
    count = points * share * sum(plan.soundings for plan in plans)
    if count > limits.MAX_SOUNDING_OBSERVATIONS:
        raise ValueError(
            f"Too many observations of points by soundings: about {count:,.0f} (at "
            f"most {limits.MAX_SOUNDING_OBSERVATIONS:,}). Use fewer points, a "
            "smaller radius, or a shorter period."
        )


def get_windows(
    start: datetime, end: datetime, unit: timedelta
) -> Iterator[Tuple[datetime, datetime]]:
    """
    Splits a period into windows of a whole number of units of time (at most
    `WINDOW`, or one unit if longer).

    Yields:
        Tuple[datetime.datetime, datetime.datetime]: The start and end of each.
    """
    window = max(1, WINDOW // unit) * unit
    while start < end:
        yield start, min(start + window, end)
        start += window


@router.post("/soundings", response_model=CeleryTask)
def enqueue_sounding_analysis(
    request: SoundingAnalysisRequest, slot: TaskSlot = Depends(analysis_slot)
):
    """
    Endpoint to enqueue a task to analyze soundings (radio occultations, limb
    scans, and reflections of navigation signals) and how they cover a region,
    in parallel by instrument and window of time.

    Args:
        request (SoundingAnalysisRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Raises:
        HTTPException: (422) if an instrument tracks no known constellations, or
            there are too many soundings.

    Returns:
        CeleryTask: Queued task.
    """
    try:
        plans = plan_soundings(request)
        points = resolve_points(request.points)
        check_observations(plans, len(points), request.radius)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    cells = resolve_cells(request.cells)
    start, end = request.start.isoformat(), request.end.isoformat()
    return enqueue_analysis(
        request,
        request.get_members(),
        [
            collect_soundings_task.s(
                plan.satellite.model_dump_json(),
                plan.index,
                source,
                start,
                end,
                window_start.isoformat(),
                window_end.isoformat(),
                request.reflection_step.total_seconds(),
            )
            for source, plan in enumerate(plans)
            for window_start, window_end in get_windows(
                request.start, request.end, plan.unit
            )
        ],
        combine_soundings_task.s(
            [
                SoundingSource(
                    satellite=plan.satellite.name,
                    instrument=plan.satellite.instruments[plan.index].name,
                    kind=plan.satellite.instruments[plan.index].type,
                ).model_dump(mode="json")
                for plan in plans
            ],
            to_geojson(points),
            to_geojson(cells),
            start,
            end,
            request.radius,
            request.get_member_colors(),
            get_weighting(request.points).value,
            sufficiency=(
                None
                if request.sufficiency is None
                else request.sufficiency.model_dump(mode="json")
            ),
            event_response=(
                None
                if request.event_response is None
                else request.event_response.model_dump(mode="json")
            ),
            value=dump_value_settings(request),
        ),
        slot,
    )


add_result_routes(
    router,
    "soundings",
    SoundingAnalysisResult,
    "Sounding analysis",
    logger,
    czml_description="its member satellites (clients show its soundings, points, "
    "and cells themselves)",
)
