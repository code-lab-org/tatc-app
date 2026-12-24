"""
Router specifications for design sweep endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging

from celery import chord, group
from fastapi import APIRouter, Depends, HTTPException

from .. import limits
from ..analysis.endpoints import add_result_routes, chunk
from ..analysis.summary import get_weighting
from ..analysis.value import ValueSettings
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..celery.utils import enqueue
from ..generation.utils import resolve_points
from ..utils.serialization import to_geojson
from .schemas import DesignResult, SweepRequest, SweepResult
from .tasks import combine_sweep_task, cover_design_task, size_design_task

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/sweep", response_model=CeleryTask)
def enqueue_sweep(request: SweepRequest, slot: TaskSlot = Depends(analysis_slot)):
    """
    Endpoint to enqueue a design sweep: the coverage of a region, and the size and
    cost of the satellites and constellations that vary, for every combination of
    the values of parameters. The whole sweep counts as one running analysis.

    Args:
        request (SweepRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Returns:
        CeleryTask: Queued task.
    """
    try:
        designs = request.build_designs()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    points = resolve_points(request.points)
    valid = [i for i, design in enumerate(designs) if design.problem is None]
    if len(valid) * len(points) > limits.MAX_SWEEP_POINTS:
        raise HTTPException(
            status_code=422,
            detail=f"Too many points: {len(valid):,} designs of {len(points):,} points "
            f"(at most {limits.MAX_SWEEP_POINTS:,} over all designs). Use fewer "
            "designs, or points farther apart.",
        )
    chunks = [to_geojson(part) for part in chunk(points)]
    settings = ValueSettings(
        members=[],
        weighting=get_weighting(request.points),
        event_response=request.event_response,
    ).model_dump(mode="json")
    sizing = request.sizing.model_dump(mode="json")
    costs = None if request.costs is None else request.costs.model_dump(mode="json")
    swept = request.get_swept_systems()
    tasks = []
    for index in valid:
        systems = [system.model_dump_json() for system in designs[index].systems]
        tasks.append(
            size_design_task.s(index, [systems[i] for i in swept], sizing, costs)
        )
        tasks.extend(
            cover_design_task.s(
                index,
                systems,
                part,
                request.start.isoformat(),
                request.end.isoformat(),
                settings,
            )
            for part in chunks
        )
    combine = combine_sweep_task.s(
        [
            DesignResult(
                values=design.values,
                satellites=None if design.problem else design.satellites,
                problem=design.problem,
            ).model_dump(mode="json")
            for design in designs
        ],
        [
            {"system": request.satellites[p.system].name, "path": p.path}
            for p in request.parameters
        ],
        len(points),
    )
    return slot.track(enqueue(chord(group(tasks), combine)))


add_result_routes(router, "sweep", SweepResult, "Design sweep", logger)
