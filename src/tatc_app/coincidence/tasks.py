"""
Task specifications for coincident observation analysis endpoints.

Coincident observations are found for each chunk of points (the observations
of a point coincide only with others of the same point), and the coincident
periods are then combined as the observations of a coverage analysis (see
`coverage.tasks.combine_coverage_task`).

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import functools
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import pandas as pd
from tatc.analysis import (
    aggregate_observations,
    collect_observations,
    find_coincident_observations,
)
from tatc.schemas import Satellite

from ..analysis.sample_sizes import drop_coarse, size_observations
from ..analysis.tasks import deserialize_members, tag
from ..analysis.value import total_coverage
from ..coverage.tasks import OBSERVATION_COLUMNS, CoverageSettings, empty_observations
from ..utils.serialization import pack_frame, unpack_frame
from ..worker import app

# joins a member's name to its instrument's while platforms are systems
# (a character not found in names)
MEMBER_SEPARATOR = "\x1f"
# separates the names of the contributors of a coincident observation
NAME_SEPARATOR = ", "


class CoincidenceSettings(CoverageSettings):
    """
    Settings of a coincidence analysis.
    """

    min_platforms: int
    max_time_difference: timedelta
    instantaneous: bool
    # the platform (system) of each member satellite, by name, or `None` if each
    # member is a platform
    platform_systems: Optional[Dict[str, str]] = None


def _to_systems(observations: pd.DataFrame, systems: Dict[str, str]) -> pd.DataFrame:
    """
    Relabels observations to find coincidences between systems: the
    `satellite` of each is its system, and its `instrument` names its member
    too, so that the observations of members of one system do not coincide
    with each other, but each member's instrument still counts once.
    """
    relabeled = observations.copy()
    relabeled["instrument"] = (
        relabeled["satellite"].astype(str)
        + MEMBER_SEPARATOR
        + relabeled["instrument"].astype(str)
    )
    relabeled["satellite"] = relabeled["satellite"].map(systems)
    return relabeled


def _from_systems(coincident: pd.DataFrame) -> pd.DataFrame:
    """
    Restores the member satellites and instruments of coincident
    observations relabeled by `_to_systems` (from the instruments, which
    name each contributor in turn).
    """
    restored = coincident.copy()
    pairs = [
        [name.split(MEMBER_SEPARATOR, 1) for name in names.split(NAME_SEPARATOR)]
        for names in restored["instrument"].astype(str)
    ]
    restored["satellite"] = [
        NAME_SEPARATOR.join(member for member, _ in contributors)
        for contributors in pairs
    ]
    restored["instrument"] = [
        NAME_SEPARATOR.join(instrument for _, instrument in contributors)
        for contributors in pairs
    ]
    return restored


def collect_fine_observations(
    points: gpd.GeoDataFrame,
    satellites: List[Satellite],
    start: datetime,
    end: datetime,
    max_sample_size: Optional[float] = None,
) -> gpd.GeoDataFrame:
    """
    Collects the observations of points by all instruments of satellites,
    without those coarser than a maximum sample size.

    Args:
        points (geopandas.GeoDataFrame): The points.
        satellites (List[tatc.schemas.Satellite]): The satellites.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        max_sample_size (Optional[float]): The largest ground sample size
            (meters) of an observation that counts (see
            `analysis.sample_sizes`), or `None` for every observation.

    Returns:
        geopandas.GeoDataFrame: The observations.
    """
    observations = collect_observations(
        points, satellites, start, end, instrument_index=None
    )
    if max_sample_size is None:
        return observations
    return drop_coarse(size_observations(observations, satellites), max_sample_size)


def select_coincident(
    observations: gpd.GeoDataFrame, settings: CoincidenceSettings
) -> gpd.GeoDataFrame:
    """
    Selects the coincident observations among those of satellites.

    Args:
        observations (geopandas.GeoDataFrame): The observations.
        settings (CoincidenceSettings): The settings.

    Returns:
        geopandas.GeoDataFrame: The coincident observations, relabeled by system
            if those are the platforms (see `_to_systems`).
    """
    if observations.empty:
        return observations
    if settings.platform_systems is not None:
        observations = _to_systems(observations, settings.platform_systems)
    return find_coincident_observations(
        observations,
        min_platforms=settings.min_platforms,
        max_time_difference=settings.max_time_difference,
        instantaneous=settings.instantaneous,
    )


def aggregate_coincident(
    observations: gpd.GeoDataFrame, settings: CoincidenceSettings
) -> gpd.GeoDataFrame:
    """
    Finds the coincident observations among those of satellites, aggregated as
    observations (see `coverage.tasks.aggregate`).

    Args:
        observations (geopandas.GeoDataFrame): The observations.
        settings (CoincidenceSettings): The settings.

    Returns:
        geopandas.GeoDataFrame: The aggregated coincident observations, with
            the contributing satellites and instruments of each.
    """
    coincident = select_coincident(observations, settings)
    if coincident.empty:
        return empty_observations()
    if settings.platform_systems is not None:
        coincident = _from_systems(coincident)
    return aggregate_observations(coincident)[OBSERVATION_COLUMNS]


@app.task
def collect_coincidence_task(points: str, satellites: list, settings: dict) -> list:
    """
    Task to collect the coincident observations of a chunk of points.

    Args:
        points (str): Packed points.
        satellites (list): List of JSON serialized :class:`tatc.schemas.Satellite` objects.
        settings (dict): JSON serialized `CoincidenceSettings`.

    Returns:
        list: Tagged (`obs`) packed aggregated coincident
            observations, and, if measured, tagged (`value`) totals with every
            member and without each (combined by
            `coverage.tasks.combine_coverage_task`).
    """
    options = CoincidenceSettings.model_validate(settings)
    targets = unpack_frame(points)
    observations = collect_fine_observations(
        targets,
        deserialize_members(satellites),
        *options.period,
        options.sample_size and options.sample_size.max_sample_size,
    )
    results = [tag("obs", pack_frame(aggregate_coincident(observations, options)))]
    if options.value is not None:
        totals = total_coverage(
            observations,
            targets,
            *options.period,
            options.value,
            select=functools.partial(select_coincident, settings=options),
        )
        results.append(tag("value", totals))
    return results
