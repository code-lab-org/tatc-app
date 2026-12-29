"""
Summaries of analysis results over a region: the shares of the region's
points with a property (such as observed at least once), distributions of
the points' statistics (such as mean revisit time), and the share of points
observed over time.

Points of a grid sample the region evenly by area, except points equally
spaced in latitude and longitude, which crowd toward the poles: each stands
for an area proportional to the cosine of its latitude, so summaries weight
them by it (`Weighting.area`).

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime, timedelta
from typing import Optional, Union

import numpy as np
import pandas as pd

from ..generation.schemas import PointGenerator, PointGeneratorMethod
from .metrics import (
    CoverageCurve,
    CoverageSummary,
    Distribution,
    EventResponseSummary,
    Histogram,
    SampleSizeSummary,
    SufficiencySummary,
    Weighting,
)

# number of bins of histograms
HISTOGRAM_BINS = 20

# number of intervals between the times at which the share of points
# observed so far is sampled
COVERAGE_SAMPLES = 200


def get_weighting(points: Union[list, PointGenerator]) -> Weighting:
    """
    Gets the weighting of the points of a request: by area for points equally
    spaced in latitude and longitude, and uniform otherwise (a Fibonacci
    lattice samples evenly by area, and listed points count the same).

    Args:
        points (Union[list, PointGenerator]): The points of a request.

    Returns:
        Weighting: The weighting.
    """
    if (
        isinstance(points, PointGenerator)
        and points.method == PointGeneratorMethod.equally_spaced
    ):
        return Weighting.area
    return Weighting.uniform


def point_weights(points: pd.DataFrame, weighting: Weighting) -> np.ndarray:
    """
    Gets the weights of points (with a point `geometry`).

    Args:
        points (pandas.DataFrame): The points.
        weighting (Weighting): The weighting.

    Returns:
        numpy.ndarray: The weights.
    """
    if weighting == Weighting.area and len(points) > 0:
        latitudes = np.array([geometry.y for geometry in points.geometry])
        # clip so a point at a pole still counts a little
        return np.clip(np.cos(np.radians(latitudes)), 1e-6, None)
    return np.ones(len(points))


def weighted_share(mask: np.ndarray, weights: np.ndarray) -> float:
    """
    Gets the weighted share of points in a mask (zero without points).
    """
    total = weights.sum()
    return float(weights[mask].sum() / total) if total > 0 else 0.0


def weighted_mean(values: np.ndarray, weights: np.ndarray) -> float:
    """
    Gets the weighted mean of the values of points (zero without points).
    """
    return float(np.average(values, weights=weights)) if weights.sum() > 0 else 0.0


def weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    """
    Gets a weighted quantile, interpolating between the midpoints of the
    cumulative weights of sorted values (the ordinary quantile for equal
    weights).

    Args:
        values (numpy.ndarray): The values.
        weights (numpy.ndarray): The weights of values.
        q (float): The quantile, between 0 and 1.

    Returns:
        float: The quantile.
    """
    order = np.argsort(values)
    values = values[order]
    weights = weights[order]
    if len(values) == 1:
        return float(values[0])
    cumulative = np.cumsum(weights) - weights / 2
    positions = (cumulative - cumulative[0]) / (cumulative[-1] - cumulative[0])
    return float(np.interp(q, positions, values))


def seconds(values: pd.Series) -> np.ndarray:
    """
    Converts durations (timedeltas, or seconds) to seconds, with NaN for
    missing values.
    """
    if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values):
        return values.to_numpy(dtype=float)
    # timedeltas (or missing values of any type, such as a column of only NaT)
    return (
        pd.to_timedelta(values.astype(object), errors="coerce")
        .dt.total_seconds()
        .to_numpy(dtype=float)
    )


def summarize_values(
    values: np.ndarray,
    weights: np.ndarray,
    min_top: float = 1.0,
    digits: int = 3,
) -> tuple[Optional[Distribution], Optional[Histogram]]:
    """
    Summarizes the (finite) values of a statistic of points as a distribution
    and a histogram.

    Args:
        values (numpy.ndarray): The values (such as seconds; NaN if none).
        weights (numpy.ndarray): The weights of points.
        min_top (float): The least top edge of the histogram (as one second
            of times), if the values are smaller.
        digits (int): The decimal digits to which to round histogram edges.

    Returns:
        tuple: The distribution and histogram, or `None` without values.
    """
    valid = np.isfinite(values)
    values = values[valid]
    weights = weights[valid]
    if len(values) == 0 or weights.sum() <= 0:
        return None, None
    distribution = Distribution(
        count=len(values),
        mean=float(np.average(values, weights=weights)),
        median=weighted_quantile(values, weights, 0.5),
        p90=weighted_quantile(values, weights, 0.9),
        max=float(values.max()),
    )
    # equal-width bins from zero to the maximum (or the least top edge)
    edges = np.linspace(0, max(float(values.max()), min_top), HISTOGRAM_BINS + 1)
    counts, _ = np.histogram(values, bins=edges, weights=weights)
    histogram = Histogram(
        edges=[round(float(e), digits) for e in edges],
        shares=[float(c) for c in counts / weights.sum()],
    )
    return distribution, histogram


def curve_times(duration: float) -> np.ndarray:
    """
    Gets the times (seconds since the start) at which a coverage curve is
    sampled: `COVERAGE_SAMPLES` intervals over the duration (seconds).
    """
    return np.linspace(0, duration, COVERAGE_SAMPLES + 1)


def sampled_curve(times: np.ndarray, shares: np.ndarray) -> CoverageCurve:
    """
    Builds a coverage curve from its sample times (rounded to milliseconds)
    and shares.
    """
    return CoverageCurve(
        times=[round(float(t), 3) for t in times],
        shares=[float(s) for s in shares],
    )


def coverage_curve(
    first_observed: np.ndarray, weights: np.ndarray, duration: float
) -> CoverageCurve:
    """
    Gets the weighted share of points observed at least once over time.

    Args:
        first_observed (numpy.ndarray): The time (seconds since the start)
            each point is first observed (NaN if never).
        weights (numpy.ndarray): The weights of points.
        duration (float): The duration (seconds) of the analysis period.

    Returns:
        CoverageCurve: The curve, sampled at `COVERAGE_SAMPLES` + 1 times.
    """
    times = curve_times(duration)
    total = weights.sum()
    if total <= 0:
        return CoverageCurve(times=times.tolist(), shares=[0.0] * len(times))
    observed = np.isfinite(first_observed)
    order = np.argsort(first_observed[observed])
    sorted_times = first_observed[observed][order]
    cumulative = np.concatenate([[0], np.cumsum(weights[observed][order])])
    counts = np.searchsorted(sorted_times, times, side="right")
    return sampled_curve(times, cumulative[counts] / total)


def summarize_coverage(
    points: pd.DataFrame,
    observations: pd.DataFrame,
    weighting: Weighting,
    start: datetime,
    end: datetime,
) -> CoverageSummary:
    """
    Summarizes coverage statistics of points.

    Args:
        points (pandas.DataFrame): The reduced statistics of points
            (`target_hash`, `samples`, mean `access` and `revisit`, and
            point `geometry`).
        observations (pandas.DataFrame): The observations (`target_hash` and
            `start`).
        weighting (Weighting): The weighting of points.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.

    Returns:
        CoverageSummary: The summary.
    """
    weights = point_weights(points, weighting)
    samples = points["samples"].to_numpy()
    access, _ = summarize_values(seconds(points["access"]), weights)
    revisit, revisit_histogram = summarize_values(seconds(points["revisit"]), weights)
    first_observed = np.full(len(points), np.nan)
    if observations is not None and not observations.empty:
        first = (
            pd.to_datetime(observations["start"], utc=True)
            .groupby(observations["target_hash"])
            .min()
        )
        first_observed = (
            (
                pd.to_datetime(points["target_hash"].map(first), utc=True)
                - pd.Timestamp(start).tz_convert("UTC")
            )
            .dt.total_seconds()
            .to_numpy(dtype=float)
        )
    return CoverageSummary(
        points=len(points),
        weighting=weighting,
        observed=weighted_share(samples >= 1, weights),
        revisited=weighted_share(samples >= 2, weights),
        access=access,
        revisit=revisit,
        revisit_histogram=revisit_histogram,
        coverage=coverage_curve(first_observed, weights, (end - start).total_seconds()),
    )


def summarize_sufficiency(  # pylint: disable=too-many-arguments,too-many-locals
    points: pd.DataFrame,
    local_time_samples: np.ndarray,
    weighting: Weighting,
    decorrelation_time: timedelta,
    standard_deviation: Optional[float] = None,
    target_relative_error: Optional[float] = None,
) -> SufficiencySummary:
    """
    Summarizes the sampling sufficiency of points.

    Args:
        points (pandas.DataFrame): The points, with their sufficiency (see
            `sufficiency.compute_sufficiency`) and point `geometry`.
        local_time_samples (numpy.ndarray): The number of samples of each
            point (rows) in each local-time bin.
        weighting (Weighting): The weighting of points.
        decorrelation_time (datetime.timedelta): The decorrelation time of
            the field.
        standard_deviation (Optional[float]): The standard deviation of the
            field, if given.
        target_relative_error (Optional[float]): The required relative error,
            if given.

    Returns:
        SufficiencySummary: The summary.
    """
    weights = point_weights(points, weighting)
    relative = points["relative_error"].to_numpy(dtype=float)
    # relative errors are shares of the field's standard deviation: bins of
    # at least 1% in all, with fine edges
    relative_error, relative_error_histogram = summarize_values(
        relative, weights, min_top=0.01, digits=6
    )
    sampling_error = None
    if "sampling_error" in points.columns:
        sampling_error, _ = summarize_values(
            points["sampling_error"].to_numpy(dtype=float), weights
        )
    # of observed points (those with an error): others have none
    effective_samples, _ = summarize_values(
        np.where(
            np.isfinite(relative),
            points["effective_samples"].to_numpy(dtype=float),
            np.nan,
        ),
        weights,
    )
    revisit_p90, _ = summarize_values(seconds(points["revisit_p90"]), weights)
    max_gap, max_gap_histogram = summarize_values(seconds(points["max_gap"]), weights)
    sufficient = None
    if target_relative_error is not None:
        # points without samples have no error, and fall short
        meets = np.nan_to_num(relative, nan=np.inf) <= target_relative_error
        sufficient = weighted_share(meets, weights)
    local_coverage = points["local_time_coverage"].to_numpy(dtype=float)
    local_coverage = np.nan_to_num(local_coverage, nan=0.0)
    totals = (np.asarray(local_time_samples, dtype=float) * weights[:, None]).sum(
        axis=0
    )
    return SufficiencySummary(
        decorrelation_time=decorrelation_time.total_seconds(),
        standard_deviation=standard_deviation,
        target_relative_error=target_relative_error,
        sufficient=sufficient,
        relative_error=relative_error,
        relative_error_histogram=relative_error_histogram,
        sampling_error=sampling_error,
        effective_samples=effective_samples,
        revisit_p90=revisit_p90,
        max_gap=max_gap,
        max_gap_histogram=max_gap_histogram,
        local_time_coverage=weighted_mean(local_coverage, weights),
        local_time_shares=[
            float(s) for s in (totals / totals.sum() if totals.sum() > 0 else totals)
        ],
    )


def summarize_sample_sizes(
    points: pd.DataFrame,
    weighting: Weighting,
    max_sample_size: Optional[float] = None,
) -> SampleSizeSummary:
    """
    Summarizes the ground sample sizes of points.

    Args:
        points (pandas.DataFrame): The points, with their sample sizes (see
            `sample_sizes.add_point_sizes`) and point `geometry`.
        weighting (Weighting): The weighting of points.
        max_sample_size (Optional[float]): The required maximum sample size
            (meters), if any.

    Returns:
        SampleSizeSummary: The summary.
    """
    weights = point_weights(points, weighting)
    median, median_histogram = summarize_values(
        points["sample_size_median"].to_numpy(dtype=float), weights
    )
    best, _ = summarize_values(points["sample_size_min"].to_numpy(dtype=float), weights)
    return SampleSizeSummary(
        max_sample_size=max_sample_size,
        observations=int(points["observations"].sum()),
        sized=int(points["observations_sized"].sum()),
        meeting=(
            None
            if max_sample_size is None
            else int(points["observations_meeting"].sum())
        ),
        median=median,
        median_histogram=median_histogram,
        best=best,
    )


def summarize_response(
    points: pd.DataFrame,
    weighting: Weighting,
    deadline: Optional[timedelta] = None,
) -> EventResponseSummary:
    """
    Summarizes the event response of points.

    Args:
        points (pandas.DataFrame): The points, with their event response (see
            `response.compute_observation_response`) and point `geometry`.
        weighting (Weighting): The weighting of points.
        deadline (Optional[datetime.timedelta]): The deadline, if any.

    Returns:
        EventResponseSummary: The summary.
    """
    weights = point_weights(points, weighting)
    response, response_histogram = summarize_values(
        seconds(points["response"]), weights
    )
    response_p90, _ = summarize_values(seconds(points["response_p90"]), weights)
    max_response, _ = summarize_values(seconds(points["max_response"]), weights)
    return EventResponseSummary(
        deadline=None if deadline is None else deadline.total_seconds(),
        within_deadline=(
            None
            if deadline is None
            else weighted_mean(points["within_deadline"].to_numpy(float), weights)
        ),
        responded=weighted_mean(points["responded"].to_numpy(float), weights),
        response=response,
        response_histogram=response_histogram,
        response_p90=response_p90,
        max_response=max_response,
    )
