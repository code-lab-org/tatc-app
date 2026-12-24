"""
Task specifications for design sweeps.

A sweep is a group of parallel tasks, one for each design and chunk of points
(which give the sums of the metrics of its points, rather than its observations),
and one for each design to size and price it, followed by a task that combines
them.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import logging
from datetime import datetime
from typing import Dict, List, Optional

from tatc import __version__ as tatc_version

from ..analysis.tasks import tag, untag
from ..analysis.value import Totals, ValueSettings, combine_totals, total_coverage
from ..coverage.tasks import aggregate, collect_sized_observations
from ..satellites import SpaceSystem, expand_members
from ..sizing.schemas import SizingOptions
from ..utils.serialization import from_geojson, to_response_json
from ..worker import app
from .costs import size_design
from .schemas import (
    SYSTEM_ADAPTER,
    DesignResult,
    DesignSize,
    SweepCosts,
    SweepResult,
    SweepSummary,
)

logger = logging.getLogger(__name__)


def deserialize_systems(systems: List[str]) -> List[SpaceSystem]:
    """
    Deserializes satellites and constellations passed to tasks.
    """
    return [SYSTEM_ADAPTER.validate_json(system) for system in systems]


def fail_design(index: int, exc: ValueError) -> dict:
    """
    Reports that a design cannot be analyzed, so the others still are.
    """
    logger.warning("Design %d of a sweep failed.", index, exc_info=exc)
    return tag("problem", [index, str(exc) or type(exc).__name__])


@app.task
def cover_design_task(
    index: int, systems: List[str], points: str, start: str, end: str, settings: dict
) -> dict:
    """
    Task to analyze the coverage of a chunk of points by a design.

    Args:
        index (int): The index of the design.
        systems (List[str]): JSON serialized satellites and constellations.
        points (str): GeoJSON serialized points.
        start (str): ISO 8601 serialized start time.
        end (str): ISO 8601 serialized end time.
        settings (dict): JSON serialized `ValueSettings` (without members).

    Returns:
        dict: Tagged (`coverage`) index and totals of the points (or tagged
            `problem`).
    """
    targets = from_geojson(points)
    period = (datetime.fromisoformat(start), datetime.fromisoformat(end))
    try:
        observations, _ = collect_sized_observations(
            targets, expand_members(deserialize_systems(systems)), *period
        )
        (totals,) = total_coverage(
            observations,
            targets,
            *period,
            ValueSettings.model_validate(settings),
            aggregate,
        )
    except ValueError as exc:
        return fail_design(index, exc)
    return tag("coverage", [index, totals])


@app.task
def size_design_task(
    index: int, systems: List[str], sizing: dict, costs: Optional[dict]
) -> dict:
    """
    Task to size (and price) the swept satellites and constellations of a design.

    Args:
        index (int): The index of the design.
        systems (List[str]): JSON serialized satellites and constellations.
        sizing (dict): JSON serialized `SizingOptions`.
        costs (Optional[dict]): JSON serialized `SweepCosts`, or `None`.

    Returns:
        dict: Tagged (`size`) index and JSON serialized `DesignSize` (or tagged
            `problem`).
    """
    options = SizingOptions.model_validate(sizing)
    try:
        size = size_design(
            deserialize_systems(systems),
            options.assumptions,
            options.start,
            None if costs is None else SweepCosts.model_validate(costs),
        )
    except ValueError as exc:
        return fail_design(index, exc)
    return tag("size", [index, size.model_dump(mode="json")])


@app.task
def combine_sweep_task(
    results: list, designs: List[dict], parameters: List[dict], points: int
) -> str:
    """
    Task to combine the results of designs.

    Args:
        results (list): Tagged results of parallel tasks.
        designs (List[dict]): JSON serialized `DesignResult` of each design,
            without its results.
        parameters (List[dict]): JSON serialized `SweptParameter` objects.
        points (int): The number of points.

    Returns:
        str: JSON serialized `SweepResult`.
    """
    combined = [DesignResult.model_validate(design) for design in designs]
    totals: Dict[int, List[Totals]] = {}
    for index, part in untag(results, "coverage"):
        totals.setdefault(index, []).append(part)
    for index, parts in totals.items():
        combined[index].metrics = combine_totals(parts)
    for index, size in untag(results, "size"):
        combined[index].size = DesignSize.model_validate(size)
    for index, problem in untag(results, "problem"):
        # (its other chunks of points do not give the metrics of the region)
        combined[index].metrics = None
        combined[index].size = None
        combined[index].problem = problem
    return to_response_json(
        SweepResult(
            summary=SweepSummary(
                parameters=parameters, designs=combined, points=points
            ),
            tatc_version=tatc_version,
        )
    )
