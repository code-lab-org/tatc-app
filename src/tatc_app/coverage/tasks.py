"""
Task specifications for coverage analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from datetime import datetime
from typing import List, NamedTuple, Optional

import geopandas as gpd
import pandas as pd
from tatc.analysis import (
    aggregate_observations,
    collect_observations,
    grid_observations,
    reduce_observations,
)
from tatc.schemas import Satellite

from ..analysis.response import compute_observation_response, grid_response
from ..analysis.sample_sizes import (
    POINT_COLUMNS,
    add_point_sizes,
    drop_coarse,
    grid_sample_sizes,
    size_observations,
    summarize_point_sizes,
)
from ..analysis.settings import PointsSettings
from ..analysis.sufficiency import compute_sufficiency, grid_sufficiency
from ..analysis.summary import (
    summarize_coverage,
    summarize_response,
    summarize_sample_sizes,
    summarize_sufficiency,
)
from ..analysis.tasks import (
    combine_animation,
    deserialize_members,
    get_cell_targets,
    tag,
    untag,
)
from ..analysis.timeline import build_timeline
from ..analysis.value import summarize_member_value, total_coverage
from ..utils.serialization import (
    concat,
    empty_frame,
    pack_frame,
    to_geojson,
    to_response_json,
    unpack_frame,
)
from ..worker import app
from .schemas import CoverageAnalysisResult, SampleSizeOptions, SufficiencyOptions

OBSERVATION_COLUMNS = [
    "target_hash",
    "satellite",
    "instrument",
    "start",
    "epoch",
    "end",
    "access",
    "revisit",
    "geometry",
]


class CoverageSettings(PointsSettings):
    """
    Settings of a coverage analysis.
    """

    sufficiency: Optional[SufficiencyOptions] = None
    sample_size: Optional[SampleSizeOptions] = None


class SizedObservations(NamedTuple):
    """
    The observations of points by each satellite, and the sample sizes of the
    observed points (see `sample_sizes.summarize_point_sizes`; of all their
    observations, before any are dropped), if sized.
    """

    observations: gpd.GeoDataFrame
    sizes: Optional[pd.DataFrame]


def empty_observations() -> gpd.GeoDataFrame:
    """
    Creates an empty data frame of aggregated observations, with the types of
    its columns.
    """
    return empty_frame(
        OBSERVATION_COLUMNS, ["start", "epoch", "end"], ["access", "revisit"]
    )


def aggregate(observations: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Aggregates the (possibly no) observations of satellites.
    """
    if observations.empty:
        return empty_observations()
    return aggregate_observations(observations)[OBSERVATION_COLUMNS]


def collect_sized_observations(
    points: gpd.GeoDataFrame,
    satellites: List[Satellite],
    start: datetime,
    end: datetime,
    sample_size: Optional[SampleSizeOptions] = None,
) -> SizedObservations:
    """
    Collects observations of points by all instruments of satellites, sizing
    their ground samples (if requested): the observations coarser than a
    maximum sample size (if any) are dropped.

    Args:
        points (geopandas.GeoDataFrame): The points.
        satellites (List[tatc.schemas.Satellite]): The satellites.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        sample_size (Optional[SampleSizeOptions]): Options to size the
            samples, or `None`.

    Returns:
        SizedObservations: The observations, and the sample sizes of points.
    """
    observations = collect_observations(
        points, satellites, start, end, instrument_index=None
    )
    sizes = None
    if sample_size is not None:
        sized = size_observations(observations, satellites)
        sizes = summarize_point_sizes(sized, sample_size.max_sample_size)
        observations = drop_coarse(sized, sample_size.max_sample_size)
    return SizedObservations(observations, sizes)


@app.task
def collect_coverage_task(points: str, satellites: list, settings: dict) -> list:
    """
    Task to collect and aggregate observations of a chunk of points.

    Args:
        points (str): Packed points.
        satellites (list): List of JSON serialized :class:`tatc.schemas.Satellite` objects.
        settings (dict): JSON serialized `CoverageSettings`.

    Returns:
        list: Tagged (`obs`) packed aggregated observations, and,
            if sized, tagged (`size`) JSON serialized sample sizes of the
            observed points, and, if measured, tagged (`value`) totals with
            every member and without each (see `value.total_coverage`).
    """
    options = CoverageSettings.model_validate(settings)
    targets = unpack_frame(points)
    observations, sizes = collect_sized_observations(
        targets, deserialize_members(satellites), *options.period, options.sample_size
    )
    results = [tag("obs", pack_frame(aggregate(observations)))]
    if sizes is not None:
        results.append(tag("size", sizes.to_json(orient="records")))
    if options.value is not None:
        totals = total_coverage(
            observations, targets, *options.period, options.value, aggregate
        )
        results.append(tag("value", totals))
    return results


def compute_coverage(
    observations: gpd.GeoDataFrame,
    points: gpd.GeoDataFrame,
    cells: gpd.GeoDataFrame,
    members: List[str],
    settings: CoverageSettings,
    sizes: Optional[pd.DataFrame] = None,
) -> dict:
    """
    Reduces aggregated observations to coverage statistics of points and
    cells, a timeline of observations, and a summary over the points.

    Args:
        observations (geopandas.GeoDataFrame): The aggregated observations.
        points (geopandas.GeoDataFrame): The points.
        cells (geopandas.GeoDataFrame): The cells.
        members (List[str]): The member satellite names.
        settings (CoverageSettings): The settings, with what else to assess.
        sizes (Optional[pandas.DataFrame]): The sample sizes of the observed
            points (see `sample_sizes.summarize_point_sizes`), if sized.

    Returns:
        dict: The `points`, `cells`, `timeline`, `cell_targets`, and
            `summary`.
    """
    epoch, end = settings.period
    weighting = settings.weighting
    sufficiency, sample_size = settings.sufficiency, settings.sample_size
    reduced = reduce_observations(observations, targets=points).reset_index(drop=True)
    gridded = grid_observations(reduced, cells)
    timeline = build_timeline(
        observations,
        epoch,
        reduced["target_hash"].tolist(),
        members,
    )
    cell_targets = get_cell_targets(reduced, cells)
    summary = summarize_coverage(reduced, observations, weighting, epoch, end)
    if sufficiency is not None:
        assessed = compute_sufficiency(
            observations,
            reduced,
            epoch,
            end,
            sufficiency.decorrelation_time,
            sufficiency.standard_deviation,
            sufficiency.local_time_bins,
        )
        reduced = assessed.points
        gridded = grid_sufficiency(reduced, gridded, cell_targets)
        summary.sufficiency = summarize_sufficiency(
            reduced,
            assessed.local_time_samples,
            weighting,
            sufficiency.decorrelation_time,
            sufficiency.standard_deviation,
            sufficiency.target_relative_error,
        )
    if sample_size is not None:
        reduced = add_point_sizes(
            reduced,
            sizes if sizes is not None else pd.DataFrame(columns=POINT_COLUMNS),
        )
        gridded = grid_sample_sizes(reduced, gridded, cell_targets)
        summary.sample_size = summarize_sample_sizes(
            reduced, weighting, sample_size.max_sample_size
        )
    if settings.event_response is not None:
        deadline = settings.event_response.deadline
        reduced = compute_observation_response(
            observations, reduced, epoch, end, deadline
        )
        gridded = grid_response(reduced, gridded, cell_targets)
        summary.event_response = summarize_response(reduced, weighting, deadline)
    return {
        "points": json.loads(to_geojson(reduced)),
        "cells": json.loads(to_geojson(gridded)),
        "timeline": timeline,
        "cell_targets": cell_targets,
        "summary": summary,
    }


@app.task
def combine_coverage_task(
    results: list, points: str, cells: str, settings: dict
) -> str:
    """
    Task to combine the observations of chunks of points into coverage
    statistics, of a coverage analysis or of others combined as one (such as
    coincidence analyses).

    Args:
        results (list): Tagged results of parallel tasks.
        points (str): Packed points.
        cells (str): Packed cells.
        settings (dict): JSON serialized `CoverageSettings` (with a `sample_size`
            only if the parallel tasks give sample sizes).

    Returns:
        str: JSON serialized `CoverageAnalysisResult`.
    """
    options = CoverageSettings.model_validate(settings)
    animation = combine_animation(results, options)
    sizes = pd.DataFrame(
        [row for data in untag(results, "size") for row in json.loads(data)],
        columns=POINT_COLUMNS,
    )
    observations = concat(
        unpack_frame(data, empty_observations()) for data in untag(results, "obs")
    )
    result = CoverageAnalysisResult(
        **compute_coverage(
            observations,
            unpack_frame(points),
            unpack_frame(cells, empty_frame(["cell_id"])),
            animation.members,
            options,
            sizes,
        ),
        **animation.fields,
    )
    if options.value is not None:
        result.summary.member_value = summarize_member_value(
            untag(results, "value"), options.value
        )
    return to_response_json(result)
