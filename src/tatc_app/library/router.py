"""
Router specifications of the designs and analysis runs that users save.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
import logging
from typing import List, Optional, Tuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import ValidationError

from .. import limits
from ..analysis.metrics import CoverageSummary
from ..auth import User, current_user
from ..celery.utils import get_task_result
from ..coincidence.schemas import CoincidenceAnalysisRequest
from ..coverage.schemas import CoverageAnalysisRequest
from ..latency.schemas import LatencyAnalysisRequest
from ..latency.summary import LatencySummary
from ..matchups.schemas import MatchupAnalysisRequest, MatchupSummary
from ..overflight.schemas import OverflightAnalysisRequest
from ..soundings.schemas import SoundingAnalysisRequest, SoundingSummary
from ..swaths.schemas import SwathAnalysisRequest
from ..swaths.summary import RegionSummary
from ..sweep.schemas import SweepRequest, SweepSummary
from ..tasking.schemas import TaskingAnalysisRequest, TaskingSummary
from .database import library
from .schemas import (
    AnalysisType,
    DesignInfo,
    DesignInput,
    RunInfo,
    RunInput,
    RunUpdate,
    SavedDesign,
    SavedRun,
)

logger = logging.getLogger(__name__)

designs_router = APIRouter()
runs_router = APIRouter()

# the request schema of each type of analysis
REQUEST_MODELS = {
    AnalysisType.coverage: CoverageAnalysisRequest,
    AnalysisType.coincidence: CoincidenceAnalysisRequest,
    AnalysisType.swaths: SwathAnalysisRequest,
    AnalysisType.latency: LatencyAnalysisRequest,
    AnalysisType.access: OverflightAnalysisRequest,
    AnalysisType.soundings: SoundingAnalysisRequest,
    AnalysisType.sweep: SweepRequest,
    AnalysisType.tasking: TaskingAnalysisRequest,
    AnalysisType.matchups: MatchupAnalysisRequest,
}

# the summary schema of each type of analysis with a summary
SUMMARY_MODELS = {
    AnalysisType.coverage: CoverageSummary,
    AnalysisType.coincidence: CoverageSummary,
    AnalysisType.latency: LatencySummary,
    AnalysisType.swaths: RegionSummary,
    AnalysisType.soundings: SoundingSummary,
    AnalysisType.sweep: SweepSummary,
    AnalysisType.tasking: TaskingSummary,
    AnalysisType.matchups: MatchupSummary,
}

# the types of analysis whose results have a summary only for some requests
# (swaths, only over a region)
OPTIONAL_SUMMARIES = {AnalysisType.swaths}


def check_capacity(table: str, user: User) -> None:
    """
    Checks a user may save another design or run.

    Raises:
        HTTPException: (409) if the user has saved the most allowed.
    """
    if library.count(table, user.id) >= limits.MAX_SAVED_ITEMS:
        raise HTTPException(
            status_code=409,
            detail=f"Too many saved {table} (at most {limits.MAX_SAVED_ITEMS}). "
            "Delete some and try again.",
        )


def not_found(kind: str) -> HTTPException:
    """
    Gets the error of a design or run that a user does not have.
    """
    return HTTPException(status_code=404, detail=f"{kind} not found.")


def check_design(design_id: Optional[UUID], user: User) -> Optional[str]:
    """
    Checks a user has a design to save runs under (if any).

    Returns:
        str: the identifier of the design (or `None` for none).

    Raises:
        HTTPException: (404) if the user does not have the design.
    """
    if design_id is None:
        return None
    if not library.has_design(user.id, str(design_id)):
        raise not_found("Design")
    return str(design_id)


# --- Designs ---


@designs_router.get("", response_model=List[DesignInfo])
def list_designs(user: User = Depends(current_user)):
    """
    Endpoint to list the saved designs of the user, latest first.
    """
    return library.list_designs(user.id)


@designs_router.post("", response_model=SavedDesign)
def save_design(design: DesignInput, user: User = Depends(current_user)):
    """
    Endpoint to save a new design of the user.
    """
    check_capacity("designs", user)
    return library.create_design(user.id, design.name, design.design)


@designs_router.get("/{design_id}", response_model=SavedDesign)
def get_design(design_id: UUID, user: User = Depends(current_user)):
    """
    Endpoint to get a saved design of the user.
    """
    design = library.get_design(user.id, str(design_id))
    if design is None:
        raise not_found("Design")
    return design


@designs_router.put("/{design_id}", response_model=SavedDesign)
def update_design(
    design_id: UUID, design: DesignInput, user: User = Depends(current_user)
):
    """
    Endpoint to replace a saved design of the user.
    """
    saved = library.update_design(user.id, str(design_id), design.name, design.design)
    if saved is None:
        raise not_found("Design")
    return saved


@designs_router.delete("/{design_id}", status_code=204)
def delete_design(design_id: UUID, user: User = Depends(current_user)):
    """
    Endpoint to delete a saved design of the user, and the runs saved under it.
    """
    if not library.delete_design(user.id, str(design_id)):
        raise not_found("Design")
    return Response(status_code=204)


# --- Runs ---


def get_run_results(
    analysis: AnalysisType, task_id: UUID
) -> Tuple[Optional[dict], Optional[str]]:
    """
    Gets what a run saves of the results of a completed analysis task: their
    summary (`None` for analyses without a summary), and the version of TAT-C
    that gave them (`None` if not recorded, or if the results of an analysis
    without a summary are not available).

    Raises:
        HTTPException: (409) if the results are not available, or (422) if
            they are not the results of the analysis.
    """
    model = SUMMARY_MODELS.get(analysis)
    try:
        result = json.loads(get_task_result(task_id, f"{analysis.value} run", logger))
    except HTTPException as exc:
        if model is None:
            return None, None
        if exc.status_code == 409:
            raise HTTPException(
                status_code=409,
                detail="The results of the run are not available (not finished, "
                "or expired). Run the analysis again to save it.",
            ) from exc
        raise
    if not isinstance(result, dict):
        result = {}
    version = result.get("tatc_version")
    if model is None:
        return None, version
    summary = result.get("summary")
    # swath analyses summarize only the coverage of a region
    if summary is None and analysis in OPTIONAL_SUMMARIES and "swaths" in result:
        return None, version
    try:
        return model.model_validate(summary).model_dump(mode="json"), version
    except (AttributeError, ValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"The task's results are not of a {analysis.value} analysis.",
        ) from exc


@runs_router.get("", response_model=List[RunInfo])
def list_runs(
    analysis: Optional[AnalysisType] = None,
    design: Optional[UUID] = None,
    user: User = Depends(current_user),
):
    """
    Endpoint to list the saved runs of the user (with their summaries),
    latest first, optionally of one type of analysis or saved under one
    design.
    """
    return library.list_runs(
        user.id,
        None if analysis is None else analysis.value,
        None if design is None else str(design),
    )


@runs_router.post("", response_model=SavedRun)
def save_run(run: RunInput, user: User = Depends(current_user)):
    """
    Endpoint to save a completed analysis run of the user: its request (to
    run it again), its design, and the summary of its results, optionally
    under a saved design.
    """
    check_capacity("runs", user)
    design_id = check_design(run.design_id, user)
    try:
        REQUEST_MODELS[run.analysis].model_validate(run.request)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {"loc": ["body", "request", *error["loc"]], "msg": error["msg"]}
                for error in exc.errors(include_url=False)
            ],
        ) from exc
    summary, tatc_version = get_run_results(run.analysis, run.task_id)
    return library.create_run(
        user.id,
        run.name,
        run.analysis.value,
        run.request,
        run.design,
        summary,
        design_id,
        tatc_version,
    )


@runs_router.get("/{run_id}", response_model=SavedRun)
def get_run(run_id: UUID, user: User = Depends(current_user)):
    """
    Endpoint to get a saved run of the user, with its inputs.
    """
    run = library.get_run(user.id, str(run_id))
    if run is None:
        raise not_found("Run")
    return run


@runs_router.patch("/{run_id}", response_model=SavedRun)
def update_run(run_id: UUID, update: RunUpdate, user: User = Depends(current_user)):
    """
    Endpoint to rename a saved run of the user, or save it under another of
    their designs (or none).
    """
    changes = {}
    if "name" in update.model_fields_set:
        changes["name"] = update.name
    if "design_id" in update.model_fields_set:
        changes["design_id"] = check_design(update.design_id, user)
    run = library.update_run(user.id, str(run_id), **changes)
    if run is None:
        raise not_found("Run")
    return run


@runs_router.delete("/{run_id}", status_code=204)
def delete_run(run_id: UUID, user: User = Depends(current_user)):
    """
    Endpoint to delete a saved run of the user.
    """
    if not library.delete_run(user.id, str(run_id)):
        raise not_found("Run")
    return Response(status_code=204)
