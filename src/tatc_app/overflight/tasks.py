"""
Task specifications for overflight (point access) analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from datetime import datetime
from typing import List, Optional

import geopandas as gpd
import pandas as pd
from tatc.analysis import (
    aggregate_observations,
    collect_observations,
    reduce_observations,
)
from tatc.schemas import Satellite

from ..analysis.settings import AnalysisSettings
from ..analysis.tasks import combine_animation, tag, untag
from ..analysis.timeline import build_timeline
from ..utils.serialization import (
    concat,
    pack_frame,
    to_geojson,
    to_response_json,
    unpack_frame,
)
from ..worker import app
from .schemas import OverflightAnalysisResult


class OverflightSettings(AnalysisSettings):
    """
    Settings of an overflight analysis.
    """

    # the instrument, or `None` for all
    instrument_index: Optional[int] = None
    # whether solar angles can be omitted to improve computation speed
    omit_solar: bool


@app.task
def collect_observations_task(points: str, satellite: str, settings: dict) -> dict:
    """
    Task to collect observations of points by one satellite.

    Args:
        points (str): Packed points.
        satellite (str): JSON serialized :class:`tatc.schemas.Satellite` object.
        settings (dict): JSON serialized `OverflightSettings`.

    Returns:
        dict: Tagged (`obs`) packed observations.
    """
    options = OverflightSettings.model_validate(settings)
    results = collect_observations(
        unpack_frame(points),
        Satellite.model_validate_json(satellite),
        *options.period,
        options.instrument_index,
        options.omit_solar,
    )
    return tag("obs", pack_frame(results))


def compute_overflights(
    observations: gpd.GeoDataFrame,
    points: gpd.GeoDataFrame,
    epoch: datetime,
    members: List[str],
) -> dict:
    """
    Computes the statistics of observations of each point and builds the
    timeline of observations by each satellite.

    Args:
        observations (geopandas.GeoDataFrame): The observations.
        points (geopandas.GeoDataFrame): The points.
        epoch (datetime.datetime): The reference time.
        members (List[str]): The member satellite names.

    Returns:
        dict: The `points` (with statistics), `observations`, and `timeline`.
    """
    if observations.empty:
        # access and revisit are durations (a bare pd.NaT would be a datetime)
        missing = pd.Series(pd.NaT, index=points.index, dtype="timedelta64[ns]")
        statistics = points.assign(samples=0, access=missing, revisit=missing)
    else:
        observations = observations.sort_values("start", ignore_index=True)
        # aggregation merges overlapping observations by several satellites
        statistics = reduce_observations(
            aggregate_observations(observations), targets=points
        )
    statistics = statistics.drop(columns="target_hash", errors="ignore")
    return {
        "points": json.loads(to_geojson(statistics)),
        "observations": json.loads(to_geojson(observations)),
        "timeline": build_timeline(
            observations, epoch, points["point_id"].tolist(), members
        ),
    }


@app.task
def combine_overflights_task(results: list, points: str, settings: dict) -> str:
    """
    Task to combine observations of points by member satellites.

    Args:
        results (list): Tagged results of parallel tasks.
        points (str): Packed points.
        settings (dict): JSON serialized `OverflightSettings`.

    Returns:
        str: JSON serialized `OverflightAnalysisResult`.
    """
    animation = combine_animation(results, OverflightSettings.model_validate(settings))
    observations = concat(unpack_frame(data) for data in untag(results, "obs"))
    return to_response_json(
        OverflightAnalysisResult(
            **compute_overflights(
                observations, unpack_frame(points), animation.epoch, animation.members
            ),
            **animation.fields,
        )
    )
