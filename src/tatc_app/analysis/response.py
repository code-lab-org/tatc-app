"""
Event response of the observations of points: the time from the onset of an
event (such as a fire's ignition), equally likely at any time of the analysis
period, to the next observation of its place, or to the delivery of the data
of an observation at or after its onset.

The waits for observations follow exactly from the periods of the
observations: an event that begins while its place is observed is answered at
once, and any other waits for the start of the next observation. (The waits of
`tatc.analysis.compute_response_statistics` are for observations at instants,
which are the same only for brief ones: a geostationary satellite would seem
to observe a point in constant view once.) The waits for deliveries are those
of `compute_response_statistics`, of observations at the times from which
their latencies are measured.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from tatc.analysis import compute_response_statistics

from .gridding import grid_columns

# quantiles of the responses of each point, by column
QUANTILE_COLUMNS = {"response_p50": 0.5, "response_p90": 0.9}
DURATION_COLUMNS = ("response", *QUANTILE_COLUMNS, "max_response")
DEADLINE_COLUMN = "within_deadline"

# how each column is gridded to cells
CELL_COLUMNS = {"responded": "mean", "response": "mean", "max_response": "max"}


def _get_waits(
    starts: np.ndarray,
    ends: np.ndarray,
    duration: float,
    deadline: Optional[float],
) -> Dict[str, float]:
    """
    Gets the statistics of the waits for the observations of a point.

    Args:
        starts (numpy.ndarray): The starts of the observations (seconds since
            the start of the analysis period).
        ends (numpy.ndarray): The ends of the observations.
        duration (float): The duration (seconds) of the analysis period.
        deadline (Optional[float]): The deadline (seconds), if any.

    Returns:
        Dict[str, float]: The value of each column (seconds for durations).
    """
    order = np.argsort(starts, kind="stable")
    starts = np.clip(starts[order], 0, duration)
    # the end of the observations so far (which may overlap)
    ends = np.maximum.accumulate(np.clip(ends[order], 0, duration))
    gaps = np.sort(
        np.clip(starts - np.concatenate([[0.0], ends[:-1]]), 0, None),
    )
    # events after the last observation are not answered
    answered = ends[-1]
    if answered <= 0:
        return {}
    # those during observations do not wait, and the waits of those in a gap
    # are uniform up to its length
    immediate = answered - gaps.sum()
    waits = np.concatenate([[0.0], gaps])
    # the time (of onsets) with at most each wait: whole shorter gaps, and
    # the wait of each longer one
    longer = np.arange(len(waits) - 1, -1, -1)
    within = immediate + np.cumsum(waits) + waits * longer
    result = {
        "responded": answered / duration,
        "response": (gaps**2).sum() / 2 / answered,
        "max_response": gaps[-1],
        **{
            column: float(np.interp(quantile * answered, within, waits))
            for column, quantile in QUANTILE_COLUMNS.items()
        },
    }
    if deadline is not None:
        result[DEADLINE_COLUMN] = (
            immediate + np.minimum(gaps, deadline).sum()
        ) / duration
    return result


def compute_observation_response(
    observations: pd.DataFrame,
    points: gpd.GeoDataFrame,
    start: datetime,
    end: datetime,
    deadline: Optional[timedelta] = None,
) -> gpd.GeoDataFrame:
    """
    Computes the event response of points to their observation.

    Args:
        observations (pandas.DataFrame): The observations (`target_hash`,
            `start`, and `end`).
        points (geopandas.GeoDataFrame): The points (`target_hash`),
            including those not observed.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        deadline (Optional[datetime.timedelta]): The deadline of a response,
            to add the share of events answered `within_deadline`.

    Returns:
        geopandas.GeoDataFrame: the points (in order), with the share of
            events answered in the period (`responded`), the mean
            (`response`), median (`response_p50`), 90th percentile
            (`response_p90`), and longest (`max_response`) wait of those
            answered, and the share of all events answered within the
            deadline (`within_deadline`), if any.
    """
    duration = (end - start).total_seconds()
    limit = None if deadline is None else deadline.total_seconds()
    waits = {}
    if not observations.empty:
        times = {
            column: (pd.to_datetime(observations[column], utc=True) - start)
            .dt.total_seconds()
            .to_numpy(dtype=float)
            for column in ("start", "end")
        }
        groups = observations.reset_index(drop=True).groupby("target_hash").indices
        waits = {
            target: _get_waits(times["start"][i], times["end"][i], duration, limit)
            for target, i in groups.items()
        }
    statistics = [waits.get(target, {}) for target in points["target_hash"]]
    result = points.copy()
    result["responded"] = [s.get("responded", 0.0) for s in statistics]
    for column in DURATION_COLUMNS:
        values = np.array([s.get(column, np.nan) for s in statistics], dtype=float)
        result[column] = pd.to_timedelta(values, unit="s")
    if deadline is not None:
        result[DEADLINE_COLUMN] = [s.get(DEADLINE_COLUMN, 0.0) for s in statistics]
    return result


def compute_delivery_response(
    latencies: pd.DataFrame,
    points: gpd.GeoDataFrame,
    start: datetime,
    end: datetime,
    deadline: Optional[timedelta] = None,
) -> gpd.GeoDataFrame:
    """
    Computes the event response of points to the delivery of data: the
    earliest downlink of an observation at or after the onset of an event.

    Args:
        latencies (pandas.DataFrame): The latencies of observations
            (`target_hash`, `observed`, and `downlinked`).
        points (geopandas.GeoDataFrame): The points (`target_hash` and
            `geometry`), including those not observed.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        deadline (Optional[datetime.timedelta]): The deadline of a response,
            to add the share of events answered `within_deadline`.

    Returns:
        geopandas.GeoDataFrame: the points (in order), with the columns of
            `compute_observation_response`.
    """
    statistics = (
        compute_response_statistics(
            latencies,
            start,
            end,
            quantiles=tuple(QUANTILE_COLUMNS.values()),
            deadline=deadline,
            delivered=True,
            targets=gpd.GeoDataFrame(
                points[["target_hash"]].reset_index(drop=True),
                geometry=points.geometry.values,
                crs=points.crs or "EPSG:4326",
            ),
            time_column="observed",
        )
        .rename(columns=lambda column: column.replace("response p", "response_p"))
        .drop_duplicates("target_hash")
        .set_index("target_hash")
    )
    result = points.copy()
    columns = ["responded", *DURATION_COLUMNS]
    if deadline is not None:
        columns.append(DEADLINE_COLUMN)
    for column in columns:
        result[column] = points["target_hash"].map(statistics[column]).to_numpy()
    return result


def grid_response(
    points: pd.DataFrame,
    cells: gpd.GeoDataFrame,
    cell_targets: Dict[str, List[int]],
) -> gpd.GeoDataFrame:
    """
    Grids the event response of points to cells: the mean `responded` and
    `within_deadline` (if any) of the points in each cell, and the mean
    `response` and longest `max_response` of those with a response.

    Args:
        points (pandas.DataFrame): The points, with their event response.
        cells (geopandas.GeoDataFrame): The cells (with a `cell_id` column).
        cell_targets (Dict[str, List[int]]): The indices of the points in
            each cell, by `cell_id` (see `tasks.get_cell_targets`).

    Returns:
        geopandas.GeoDataFrame: the cells, with the event response of each.
    """
    reductions = dict(CELL_COLUMNS)
    if DEADLINE_COLUMN in points.columns:
        reductions[DEADLINE_COLUMN] = "mean"
    return grid_columns(points, cells, cell_targets, reductions)
