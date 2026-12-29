"""
Router specifications for coverage analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging

from fastapi import APIRouter, Depends

from ..analysis.endpoints import (
    add_result_routes,
    chunk,
    enqueue_analysis,
    serialize_members,
)
from ..celery.quota import TaskSlot, analysis_slot
from ..celery.schemas import CeleryTask
from ..generation.utils import resolve_cells, resolve_points
from ..utils.serialization import pack_frame
from .schemas import CoverageAnalysisRequest, CoverageAnalysisResult
from .tasks import CoverageSettings, collect_coverage_task, combine_coverage_task

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/coverage", response_model=CeleryTask)
def enqueue_coverage_analysis(
    request: CoverageAnalysisRequest, slot: TaskSlot = Depends(analysis_slot)
):
    """
    Endpoint to enqueue a task to perform coverage analysis, in parallel by
    chunks of points (each observed by all member satellites).

    Args:
        request (CoverageAnalysisRequest): User request.
        slot (TaskSlot): Slot reserved for the user's analysis.

    Returns:
        CeleryTask: Queued task.
    """
    members = request.get_members()
    serialized = serialize_members(members)
    points = resolve_points(request.points)
    cells = resolve_cells(request.cells)
    settings = CoverageSettings.dump(request)
    return enqueue_analysis(
        request,
        members,
        [
            collect_coverage_task.s(pack_frame(points_chunk), serialized, settings)
            for points_chunk in chunk(points)
        ],
        combine_coverage_task.s(pack_frame(points), pack_frame(cells), settings),
        slot,
    )


add_result_routes(
    router,
    "coverage",
    CoverageAnalysisResult,
    "Coverage analysis",
    logger,
    czml_description="its member satellites (clients animate its points and "
    "cells from the observation timeline)",
)
