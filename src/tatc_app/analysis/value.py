"""
Value of the members of a design: how the statistics of a region change
without each satellite (or constellation), ground station, or relay.

The statistics are weighted means over the points of a region, so each
parallel task gives, for its chunk of points, the weighted sums of the points'
values with every member and without each, from the observations (or links) it
already has, and `summarize_member_value` adds them up. Other analyses (of
tasking and matchups) summarize their results again without each member, and
`build_member_value` puts those summaries together.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime
from typing import Callable, Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import BaseModel
from tatc.utils.geometry import hash_geometry

from .metrics import MemberValue, MemberValueSummary, ValueMetrics, Weighting
from .response import DEADLINE_COLUMN, compute_observation_response
from .schemas import EventResponseOptions, ValuedMember
from .summary import point_weights, seconds

# the weighted sum of the values of points, and the sum of the weights of those
# with a value, of each metric
Totals = Dict[str, List[float]]


class ValueSettings(BaseModel):
    """
    What parallel tasks need to measure the value of members.
    """

    members: List[ValuedMember]
    weighting: Weighting
    event_response: Optional[EventResponseOptions] = None


def total_metrics(
    points: pd.DataFrame, metrics: Dict[str, np.ndarray], settings: ValueSettings
) -> Totals:
    """
    Adds up metrics of points, with the columns of their event response, if
    assessed.

    Args:
        points (pandas.DataFrame): The points (with a point `geometry`).
        metrics (Dict[str, numpy.ndarray]): The values of points (NaN for
            none) of each metric (a field of `ValueMetrics`).
        settings (ValueSettings): The settings.

    Returns:
        Dict[str, List[float]]: The totals of each metric.
    """
    values = dict(metrics)
    if settings.event_response is not None:
        values["responded"] = points["responded"].to_numpy(float)
        values["response"] = seconds(points["response"])
        if DEADLINE_COLUMN in points:
            values["within_deadline"] = points[DEADLINE_COLUMN].to_numpy(float)
    weights = point_weights(points, settings.weighting)
    totals = {}
    for name, value in values.items():
        valid = np.isfinite(value)
        totals[name] = [
            float((value[valid] * weights[valid]).sum()),
            float(weights[valid].sum()),
        ]
    return totals


def merge_periods(observations: pd.DataFrame) -> pd.DataFrame:
    """
    Merges the overlapping observations of each target into its periods of
    coverage, as `tatc.analysis.aggregate_observations` does, but without the
    geometry and contributors of each, which take most of its time.

    Args:
        observations (pandas.DataFrame): The observations (`target_hash`,
            `start`, and `end`).

    Returns:
        pandas.DataFrame: The `target_hash`, `start`, and `end` of periods, in
            order of target and time, and the `revisit` (seconds) of each since
            the last of its target (NaN for the first).
    """
    # (the columns of an empty data frame may have no type)
    frame = pd.DataFrame(
        {
            "target_hash": observations["target_hash"],
            "start": pd.to_datetime(observations["start"], utc=True),
            "end": pd.to_datetime(observations["end"], utc=True),
        }
    ).sort_values(["target_hash", "start"], kind="stable", ignore_index=True)
    target = pd.Series(pd.factorize(frame["target_hash"])[0])
    # a period starts with each target, and with each observation that starts after
    # all those before it have ended
    reach = frame["end"].groupby(target).cummax()
    is_first = target != target.shift()
    starts = is_first | (frame["start"] > reach.shift())
    periods = frame[starts].copy()
    # the last observation of a period is that before the next
    periods["end"] = reach[starts.shift(-1, fill_value=True)].array
    revisit = (periods["start"] - periods["end"].shift()).dt.total_seconds()
    periods["revisit"] = revisit.mask(is_first[starts])
    return periods.reset_index(drop=True)


def total_coverage(  # pylint: disable=too-many-arguments
    observations: gpd.GeoDataFrame,
    points: gpd.GeoDataFrame,
    start: datetime,
    end: datetime,
    settings: ValueSettings,
    *,
    select: Optional[Callable[[gpd.GeoDataFrame], pd.DataFrame]] = None,
) -> List[Totals]:
    """
    Adds up the coverage of points with every member and without each.

    Args:
        observations (geopandas.GeoDataFrame): The observations of each
            satellite (not aggregated).
        points (geopandas.GeoDataFrame): The points.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        settings (ValueSettings): The settings.
        select (Optional[Callable]): Selects the observations that count among
            those of some members (such as coincident ones), or `None` for all.

    Returns:
        List[Dict[str, List[float]]]: The totals with every member, then those
            without each (in order).
    """
    targets = points.reset_index(drop=True).assign(
        target_hash=[hash_geometry(point) for point in points.geometry]
    )
    if select is None:
        # (the other columns are not needed)
        observations = pd.DataFrame(
            observations[["satellite", "target_hash", "start", "end"]]
        )

    def total(subset: pd.DataFrame) -> Totals:
        periods = merge_periods(subset if select is None else select(subset))
        by_target = periods.groupby("target_hash")["revisit"]
        samples = by_target.size().reindex(targets["target_hash"], fill_value=0)
        # (to the nanosecond, as `tatc.analysis.reduce_observations`)
        revisit = pd.to_timedelta(by_target.mean(), unit="s")
        reduced = targets
        if settings.event_response is not None:
            reduced = compute_observation_response(
                periods, targets, start, end, settings.event_response.deadline
            )
        return total_metrics(
            reduced,
            {
                "observed": (samples >= 1).to_numpy(float),
                "revisited": (samples >= 2).to_numpy(float),
                "revisit": seconds(revisit.reindex(targets["target_hash"])),
            },
            settings,
        )

    return [
        total(observations),
        *(
            total(observations[~observations["satellite"].isin(member.satellites)])
            for member in settings.members
        ),
    ]


def combine_totals(parts: List[Totals]) -> ValueMetrics:
    """
    Combines the totals of chunks of points into the metrics of the region.

    Args:
        parts (List[Dict[str, List[float]]]): The totals of each chunk of points.

    Returns:
        ValueMetrics: The metrics.
    """
    metrics = {}
    for name in parts[0] if parts else []:
        total, weight = np.sum([part[name] for part in parts], axis=0)
        metrics[name] = float(total / weight) if weight > 0 else None
    return ValueMetrics(**metrics)


def build_member_value(
    metrics: List[ValueMetrics], members: List[ValuedMember]
) -> MemberValueSummary:
    """
    Builds the value of members from the metrics of a design.

    Args:
        metrics (List[ValueMetrics]): The metrics with every member, then those
            without each (in order).
        members (List[ValuedMember]): The members.

    Returns:
        MemberValueSummary: The value of each member.
    """
    return MemberValueSummary(
        design=metrics[0],
        members=[
            MemberValue(
                name=member.name,
                kind=member.kind,
                satellites=len(member.satellites) or None,
                without=without,
            )
            for member, without in zip(members, metrics[1:])
        ],
    )


def summarize_member_value(
    parts: List[List[Totals]], settings: ValueSettings
) -> MemberValueSummary:
    """
    Combines the totals of chunks of points into the metrics of the region.

    Args:
        parts (List[List[Dict[str, List[float]]]]): The totals of each chunk of
            points, with every member and without each.
        settings (ValueSettings): The settings.

    Returns:
        MemberValueSummary: The metrics with every member and without each.
    """
    return build_member_value(
        [
            combine_totals([part[i] for part in parts])
            for i in range(len(settings.members) + 1)
        ],
        settings.members,
    )
