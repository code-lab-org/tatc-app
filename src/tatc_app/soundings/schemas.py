"""
Schema specifications for analyses of soundings: the radio occultations, limb
scans, and reflections of the sounders that satellites carry.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import timedelta
from enum import Enum
from typing import ClassVar, Dict, List, Optional

from geojson_pydantic import FeatureCollection
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

from ..analysis.schemas import (
    AnimatedResult,
    EventResponseOptions,
    PointsCellsAnalysisRequest,
)
from ..analysis.summary import CoverageSummary
from ..analysis.timeline import Timeline
from ..coverage.schemas import SufficiencyOptions
from ..satellites import is_sounder

# width (degrees) of the bands of latitude, and number of intervals of the
# (local solar) day, in which to count soundings
LATITUDE_BAND = 10
LOCAL_TIME_BINS = 24


class SoundingKind(str, Enum):
    """
    A kind of sounding, by the type of instrument that collects it.
    """

    limb = "limb"
    occultation = "occultation"
    reflectometry = "reflectometry"


class SoundingAnalysisRequest(PointsCellsAnalysisRequest):
    """
    User request to analyze the soundings of satellites, and how they cover a
    region: a sounding observes the points within a radius of it.
    """

    analyzes_soundings: ClassVar[bool] = True

    radius: float = Field(
        250e3,
        gt=0,
        le=2000e3,
        description="Distance (meters) from a point within which a sounding "
        "observes it.",
    )
    reflection_step: timedelta = Field(
        timedelta(seconds=60),
        ge=timedelta(seconds=1),
        le=timedelta(hours=1),
        description="Time step (seconds, or an ISO 8601 duration) at which to "
        "sample the reflections of reflectometry receivers, each sample being a "
        "sounding.",
    )
    sufficiency: Optional[SufficiencyOptions] = Field(
        None,
        description="Options to also assess sampling sufficiency (`null` to "
        "skip it).",
    )
    event_response: Optional[EventResponseOptions] = Field(
        None,
        description="Options to also assess the response to events: the time from "
        "the onset of an event at a point to its next sounding (`null` to skip "
        "it).",
    )

    @field_validator("reflection_step")
    @classmethod
    def validate_reflection_step(cls, value: timedelta) -> timedelta:
        """
        Validates the step of reflections is a whole number of seconds.
        """
        if value % timedelta(seconds=1):
            raise ValueError("The step of reflections must be whole seconds.")
        return value

    @model_validator(mode="after")
    def validate_sounders(self) -> "SoundingAnalysisRequest":
        """
        Validates every satellite and constellation carries a sounder.
        """
        without = [
            system.name
            for system in self.satellites
            if not any(is_sounder(instrument) for instrument in system.instruments)
        ]
        if without:
            raise ValueError(
                "An analysis of soundings requires satellites with limb, "
                "occultation, or reflectometry instruments. Without any: "
                f"{', '.join(without)}."
            )
        return self


class SoundingSource(BaseModel):
    """
    An instrument of a satellite that collects soundings.
    """

    satellite: str = Field(..., description="Name of the satellite.")
    instrument: str = Field(..., description="Name of the instrument.")
    kind: SoundingKind = Field(..., description="Kind of its soundings.")


class Soundings(BaseModel):
    """
    Soundings in order of time, as columns with a value for each.
    """

    epoch: AwareDatetime = Field(..., description="Reference time (t=0).")
    sources: List[SoundingSource] = Field(
        ..., description="Instruments that collect soundings."
    )
    transmitters: List[str] = Field(
        ..., description="Navigation satellites whose signals are received."
    )
    source: List[int] = Field(..., description="Index of its instrument.")
    time: List[float] = Field(
        ..., description="Representative time (seconds since epoch)."
    )
    longitude: List[float] = Field(
        ...,
        description="Longitude (degrees) of its representative tangent point, "
        "or specular point.",
    )
    latitude: List[float] = Field(
        ..., description="Latitude (degrees) of its representative point."
    )
    transmitter: List[int] = Field(
        ..., description="Index of its transmitter (-1 for none, of limb scans)."
    )
    rising: List[int] = Field(
        ...,
        description="Whether an occultation is rising (1) or setting (0; -1 for "
        "other soundings).",
    )


class SourceCounts(SoundingSource):
    """
    Number of soundings of an instrument.
    """

    soundings: int = Field(..., description="Number of its soundings.")
    in_region: int = Field(..., description="Number of those in the region.")
    rising: Optional[int] = Field(
        None, description="Number of rising occultations, of an occultation receiver."
    )


class SoundingCounts(BaseModel):
    """
    Numbers of soundings, and how those in the region are spread.
    """

    radius: float = Field(
        ..., description="Distance (meters) within which a sounding observes a point."
    )
    total: int = Field(..., description="Number of soundings anywhere.")
    in_region: int = Field(
        ..., description="Number of soundings within the cells of the region."
    )
    per_day: float = Field(
        ..., description="Mean number of soundings in the region each day."
    )
    sources: List[SourceCounts] = Field(
        ..., description="Number of soundings of each instrument."
    )
    latitude_shares: List[float] = Field(
        ...,
        description=f"Share of the soundings in the region in each {LATITUDE_BAND} "
        "degree band of latitude, from the south pole.",
    )
    local_time_shares: List[float] = Field(
        ...,
        description="Share of the soundings in the region in each hour of the "
        "(local mean solar) day, from midnight.",
    )


class SoundingSummary(CoverageSummary):
    """
    Summary of the coverage of the points of a region by soundings.
    """

    soundings: SoundingCounts = Field(..., description="Numbers of soundings.")


class SoundingAnalysisResult(AnimatedResult):
    """
    Response to provide the results of an analysis of soundings.
    """

    soundings: Soundings = Field(..., description="The soundings.")
    points: FeatureCollection = Field(
        ...,
        description="Point-level statistics, for every point: the number of "
        "`soundings` within the radius, and those of a coverage analysis "
        "(`target_hash`, `samples`, mean `access` and `revisit` in seconds, and "
        "any of sampling sufficiency and event response), in which soundings "
        "that overlap in time are one sample.",
    )
    cells: FeatureCollection = Field(
        ...,
        description="Cell-level statistics, for every cell: the mean number of "
        "`soundings` of its points, and those of a coverage analysis.",
    )
    timeline: Timeline = Field(
        ..., description="Observations of points (in the order of `points`)."
    )
    cell_targets: Dict[str, List[int]] = Field(
        {}, description="Indices of the points within each cell, by `cell_id`."
    )
    summary: Optional[SoundingSummary] = Field(
        None, description="Summary of the soundings and their coverage."
    )
