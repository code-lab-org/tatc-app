"""
Models of the summaries of analysis results (see `analysis.summary`), which
several types of analysis share.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class Weighting(str, Enum):
    """
    Weighting of points in summaries.
    """

    # each point stands for an area proportional to the cosine of its latitude
    area = "area"
    # each point counts the same
    uniform = "uniform"


class Distribution(BaseModel):
    """
    Weighted distribution of a statistic (in its units: seconds for times)
    over the points with a value.
    """

    count: int = Field(..., description="Number of points with a value.")
    mean: float = Field(..., description="Weighted mean.")
    median: float = Field(..., description="Weighted median.")
    p90: float = Field(..., description="Weighted 90th percentile.")
    max: float = Field(..., description="Maximum.")


class Histogram(BaseModel):
    """
    Weighted histogram of a statistic (in its units: seconds for times) over
    the points with a value.
    """

    edges: List[float] = Field(..., description="Edges of equal-width bins, from zero.")
    shares: List[float] = Field(
        ..., description="Weighted share of the points with a value in each bin."
    )


class CoverageCurve(BaseModel):
    """
    Weighted share of points observed at least once, over time.
    """

    times: List[float] = Field(
        ..., description="Times (seconds since the start of the analysis)."
    )
    shares: List[float] = Field(
        ..., description="Weighted share of points observed by each time."
    )


class SufficiencySummary(BaseModel):
    """
    Summary of the sampling sufficiency of the points of a region.
    """

    decorrelation_time: float = Field(
        ..., description="Decorrelation time of the field (seconds)."
    )
    standard_deviation: Optional[float] = Field(
        None, description="Standard deviation of the field, if given."
    )
    target_relative_error: Optional[float] = Field(
        None, description="Required relative error, if given."
    )
    sufficient: Optional[float] = Field(
        None,
        description="Weighted share of points whose relative error is at most "
        "the target (points not observed have none, and fall short).",
    )
    relative_error: Optional[Distribution] = Field(
        None,
        description="Distribution of the sampling error relative to the field's "
        "standard deviation, of observed points.",
    )
    relative_error_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the relative error."
    )
    sampling_error: Optional[Distribution] = Field(
        None,
        description="Distribution of the sampling error (in the units of the "
        "field), given its standard deviation.",
    )
    effective_samples: Optional[Distribution] = Field(
        None,
        description="Distribution of the effective number of independent "
        "samples of observed points.",
    )
    revisit_p90: Optional[Distribution] = Field(
        None,
        description="Distribution of the 90th percentile time (seconds) between "
        "consecutive samples, of points observed at least twice.",
    )
    max_gap: Optional[Distribution] = Field(
        None,
        description="Distribution of the longest time (seconds) without a "
        "sample, including from the start and to the end of the period (the "
        "whole period for points not observed).",
    )
    max_gap_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the longest time without a sample."
    )
    local_time_coverage: float = Field(
        ...,
        description="Weighted mean share of the intervals of the day in which "
        "points are sampled.",
    )
    local_time_shares: List[float] = Field(
        ...,
        description="Weighted share of all samples in each equal interval of "
        "the (local solar) day, from midnight.",
    )


class SampleSizeSummary(BaseModel):
    """
    Summary of the ground sample sizes of the observations of the points of a
    region (in meters).
    """

    max_sample_size: Optional[float] = Field(
        None, description="Required maximum sample size (meters), if any."
    )
    observations: int = Field(
        ..., description="Number of observations of the points (by each satellite)."
    )
    sized: int = Field(
        ...,
        description="Number of observations with a sample size (by instruments "
        "with pixels).",
    )
    meeting: Optional[int] = Field(
        None,
        description="Number of observations at most the maximum sample size "
        "(which count toward coverage), if required.",
    )
    median: Optional[Distribution] = Field(
        None,
        description="Distribution of the median sample size (meters) of points "
        "with a sized observation.",
    )
    median_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the median sample size (meters)."
    )
    best: Optional[Distribution] = Field(
        None,
        description="Distribution of the smallest sample size (meters) of "
        "points with a sized observation.",
    )


class EventResponseSummary(BaseModel):
    """
    Summary of the response to events that begin at any point of a region and
    any time of the analysis period, with equal chance.
    """

    deadline: Optional[float] = Field(
        None, description="Deadline of a response (seconds), if given."
    )
    within_deadline: Optional[float] = Field(
        None,
        description="Share of events answered within the deadline, if given "
        "(those not answered in the period fall short).",
    )
    responded: float = Field(
        ...,
        description="Share of events answered in the period (those after the "
        "last observation, or delivery, of a point are not).",
    )
    response: Optional[Distribution] = Field(
        None,
        description="Distribution of the mean response time (seconds) of "
        "points, to events that are answered.",
    )
    response_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the mean response time."
    )
    response_p90: Optional[Distribution] = Field(
        None,
        description="Distribution of the 90th percentile response time "
        "(seconds) of points.",
    )
    max_response: Optional[Distribution] = Field(
        None,
        description="Distribution of the longest response time (seconds) of " "points.",
    )


class MemberKind(str, Enum):
    """
    What a member of a design is.
    """

    satellite = "satellite"
    constellation = "constellation"
    ground_station = "ground_station"
    relay = "relay"


class ValueMetrics(BaseModel):
    """
    Metrics by which to measure the value of members: those of the summary that
    the analysis gives (of a region, weighted over points alike), or `null` if
    nothing has a value, such as the mean revisit time without any revisit.
    """

    observed: Optional[float] = Field(
        None, description="Share of points observed (or with a coincidence)."
    )
    revisited: Optional[float] = Field(
        None, description="Share of points observed at least twice."
    )
    revisit: Optional[float] = Field(
        None, description="Mean revisit time (seconds) of those points."
    )
    downlinked: Optional[float] = Field(
        None, description="Share of points with an observation downlinked."
    )
    latency: Optional[float] = Field(
        None, description="Mean latency (seconds) of those points."
    )
    volume: Optional[float] = Field(
        None, description="Data (bits) delivered to the ground, with a data flow."
    )
    responded: Optional[float] = Field(
        None, description="Share of events answered, if assessed."
    )
    response: Optional[float] = Field(
        None,
        description="Mean response time (seconds) of points, if assessed. Of "
        "tasking, the mean time from the onset of requests to the delivery of "
        "their images, with ground stations.",
    )
    within_deadline: Optional[float] = Field(
        None, description="Share of events answered within the deadline, if any."
    )
    priority_share: Optional[float] = Field(
        None, description="Share of the total priority of requests that is imaged."
    )
    imaged: Optional[float] = Field(None, description="Share of requests imaged.")
    delivered: Optional[float] = Field(
        None,
        description="Share of requests whose image is delivered, with ground "
        "stations.",
    )
    reachable: Optional[float] = Field(
        None,
        description="Share of requests that a satellite has an opportunity to image.",
    )
    wait: Optional[float] = Field(
        None,
        description="Mean time (seconds) from the onset of requests to their image.",
    )
    matched_sites: Optional[float] = Field(
        None, description="Share of sites with any matchup."
    )
    site_matchups_per_day: Optional[float] = Field(
        None, description="Mean matchups of each site in a day."
    )
    site_interval: Optional[float] = Field(
        None,
        description="Mean time (seconds) between the matchups of sites with several.",
    )
    matched_radars: Optional[float] = Field(
        None, description="Share of radars with any matchup."
    )
    radar_matchups_per_day: Optional[float] = Field(
        None, description="Mean matchups of each radar in a day."
    )
    flight_share: Optional[float] = Field(
        None, description="Share of the length of flights that satellites match."
    )
    flight_matchups: Optional[float] = Field(
        None, description="Number of matchups with flights."
    )


class MemberValue(BaseModel):
    """
    The value of a member of a design: what the metrics are without it.
    """

    name: str = Field(..., description="Name of the member.")
    kind: MemberKind = Field(..., description="What the member is.")
    satellites: Optional[int] = Field(
        None, description="Number of satellites, of a satellite or constellation."
    )
    without: ValueMetrics = Field(
        ..., description="Metrics of the design without the member."
    )


class MemberValueSummary(BaseModel):
    """
    The value of each member of a design. Mean times are over the points that
    have a value, which are fewer without some members, so compare them
    together with the shares of points.
    """

    design: ValueMetrics = Field(..., description="Metrics with every member.")
    members: List[MemberValue] = Field(
        ..., description="Value of each member, in the order of the design."
    )


class CoverageSummary(BaseModel):
    """
    Summary of coverage over the points of a region.
    """

    points: int = Field(..., description="Number of points.")
    weighting: Weighting = Field(..., description="Weighting of points.")
    observed: float = Field(
        ..., description="Weighted share of points observed at least once."
    )
    revisited: float = Field(
        ...,
        description="Weighted share of points observed at least twice (which "
        "have a revisit time).",
    )
    access: Optional[Distribution] = Field(
        None, description="Distribution of the mean access time of observed points."
    )
    revisit: Optional[Distribution] = Field(
        None,
        description="Distribution of the mean revisit time of points observed "
        "at least twice.",
    )
    revisit_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the mean revisit time."
    )
    coverage: CoverageCurve = Field(
        ..., description="Share of points observed at least once, over time."
    )
    sufficiency: Optional[SufficiencySummary] = Field(
        None, description="Summary of sampling sufficiency, if assessed."
    )
    sample_size: Optional[SampleSizeSummary] = Field(
        None, description="Summary of ground sample sizes, if sized."
    )
    event_response: Optional[EventResponseSummary] = Field(
        None,
        description="Summary of the response to events, from their onset to "
        "the next observation, if assessed.",
    )
    member_value: Optional[MemberValueSummary] = Field(
        None, description="Value of each member of the design, if measured."
    )
