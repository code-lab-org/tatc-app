"""
Schema specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from typing import Dict, List, Literal, Optional

from geojson_pydantic import FeatureCollection
from pydantic import Field, field_validator
from tatc.schemas import GroundStation

from ..analysis.schemas import (
    AnimatedResult,
    EventResponseOptions,
    PointsCellsAnalysisRequest,
)
from ..analysis.summary import LatencySummary
from ..analysis.timeline import Timeline


class LatencyAnalysisRequest(PointsCellsAnalysisRequest):
    """
    User request to perform latency analysis.
    """

    stations: List[GroundStation] = Field(
        ...,
        min_length=1,
        description="Ground stations to which observations can be downlinked.",
    )
    during_contact: Literal["next", "end", "immediate"] = Field(
        "end",
        description="Downlink of an observation made during a contact: at the "
        "`end` of that contact, at the `next` contact, or `immediate`.",
    )
    event_response: Optional[EventResponseOptions] = Field(
        None,
        description="Options to also assess the response to events: the time from "
        "the onset of an event at a point to the earliest downlink of an "
        "observation of it made since (`null` to skip it). Each observation "
        "counts once, when it is `observed`, however long it lasts.",
    )

    @field_validator("stations")
    @classmethod
    def validate_station_names(
        cls, stations: List[GroundStation]
    ) -> List[GroundStation]:
        """
        Validates ground station names are unique.
        """
        names = [station.name for station in stations]
        if len(set(names)) < len(names):
            raise ValueError("Ground station names must be unique.")
        return stations


class LatencyAnalysisResult(AnimatedResult):
    """
    Response to provide latency analysis results.
    """

    points: FeatureCollection = Field(
        ...,
        description="Point-level latency statistics (`target_hash`, `samples`, "
        "mean `latency` in seconds), for every point. With event response, "
        "also the share of events `responded` to, the mean `response`, "
        "`response_p50`, `response_p90`, and longest `max_response` (in "
        "seconds, to events that are answered), and `within_deadline`, given a "
        "deadline (the share of all events answered within it).",
    )
    cells: FeatureCollection = Field(
        ...,
        description="Cell-level latency statistics (`cell_id`, `samples`, mean "
        "`latency` in seconds), for every cell. With event response, also the "
        "mean `responded`, `response`, and `within_deadline`, and the longest "
        "`max_response`, of its points.",
    )
    timeline: Timeline = Field(
        ...,
        description="Observations of points (in the order of `points`) from "
        "the time `observed` (start) to the time `downlinked` (end).",
    )
    contacts: Timeline = Field(
        ..., description="Contacts between satellites and ground stations."
    )
    stations: List[GroundStation] = Field(..., description="Ground stations.")
    cell_targets: Dict[str, List[int]] = Field(
        {}, description="Indices of the points within each cell, by `cell_id`."
    )
    summary: Optional[LatencySummary] = Field(
        None, description="Summary of data latency over the points."
    )
