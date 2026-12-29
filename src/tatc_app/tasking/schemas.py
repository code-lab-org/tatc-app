"""
Schema specifications for tasking analyses: schedules of the images of
requested targets by agile satellites, which turn to point at one at a time.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import timedelta
from enum import Enum
from typing import List, Literal, Optional, Union

from geojson_pydantic import FeatureCollection
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator
from tatc.schemas import Agility, GroundStation

from .. import limits
from ..analysis.schemas import (
    AnimatedResult,
    ValuedAnalysisRequest,
    ValuedMember,
    check_listed,
)
from ..analysis.summary import (
    Distribution,
    Histogram,
    MemberKind,
    MemberValueSummary,
)
from ..analysis.timeline import Timeline
from ..generation.schemas import PointGenerator
from ..satellites import validate_views
from ..utils.schemas import CamelModel


class ImagingRequest(CamelModel):
    """
    A request for an image of a place, by any satellite.
    """

    name: Optional[str] = Field(None, description="Name of the place.")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude (degrees).")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude (degrees).")
    elevation: float = Field(
        0, allow_inf_nan=False, description="Elevation (meters) above the ellipsoid."
    )
    priority: float = Field(
        1, gt=0, allow_inf_nan=False, description="Priority (higher is first)."
    )
    onset: Optional[AwareDatetime] = Field(
        None,
        description="Time from which it may be imaged, such as when an event begins "
        "(`null` for the start of the analysis period).",
    )
    expires: Optional[AwareDatetime] = Field(
        None,
        description="Time by which it must be imaged (`null` for the end of the "
        "analysis period).",
    )
    dwell: Optional[timedelta] = Field(
        None,
        gt=timedelta(0),
        description="Time (seconds, or an ISO 8601 duration) to image it (`null` for "
        "the `dwell` time of the analysis).",
    )

    @model_validator(mode="after")
    def validate_window(self) -> "ImagingRequest":
        """
        Validates the request expires after its onset.
        """
        if self.onset is not None and self.expires is not None:
            if self.expires <= self.onset:
                raise ValueError("A request must expire after its onset.")
        return self


class TaskingAnalysisRequest(ValuedAnalysisRequest):
    """
    User request to schedule the images of requested targets by agile satellites.
    Each satellite points its first instrument that views targets, within its field
    of regard, which is how far the satellite can point it from nadir (half to each
    side).
    """

    requests: Union[List[ImagingRequest], PointGenerator] = Field(
        ...,
        description="Requests for images, or a grid of points to request an image "
        "of each.",
    )
    agility: Agility = Field(
        Agility(max_rate=1),
        description="How quickly satellites turn from one target to the next: "
        "their maximum rate (degrees per second), and any acceleration, time to "
        "settle, or table of times.",
    )
    dwell: timedelta = Field(
        timedelta(seconds=10),
        gt=timedelta(0),
        description="Time (seconds, or an ISO 8601 duration) to image a target.",
    )
    order: Literal["priority", "flexibility"] = Field(
        "priority",
        description="Order in which to schedule requests, each at the earliest time "
        "that fits those before it: by `priority` (then the earliest to expire), or "
        "by `flexibility` (the fewest opportunities first, for more images).",
    )
    max_images_per_orbit: Optional[int] = Field(
        None,
        ge=1,
        description="Most images of each satellite in each orbit, such as for "
        "limited power or data (`null` for no limit).",
    )
    stations: List[GroundStation] = Field(
        [],
        description="Ground stations through which satellites receive requests and "
        "deliver images, at their contacts. Without any, satellites know of each "
        "request at its onset, and the delivery of images is not analyzed.",
    )
    command_delay: timedelta = Field(
        timedelta(0),
        ge=timedelta(0),
        description="Time (seconds, or an ISO 8601 duration) from the onset of a "
        "request until it may be sent to a satellite, such as to plan it (with "
        "`stations`).",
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

    @model_validator(mode="after")
    def validate_requests(self) -> "TaskingAnalysisRequest":
        """
        Validates there are requests (within limits), and satellites with
        instruments that view targets.
        """
        validate_views(self.satellites)
        if isinstance(self.requests, list) and not self.requests:
            raise ValueError("At least one request is required.")
        check_listed("requests", self.requests, limits.MAX_TASKING_REQUESTS)
        if self.command_delay and not self.stations:
            raise ValueError("A command delay requires ground stations.")
        return self

    def get_valued_members(self) -> List[ValuedMember]:
        """
        Gets the members of the design whose value to measure.

        Returns:
            List[ValuedMember]: The satellites (or constellations) and ground
                stations, none if not requested.
        """
        if self.member_value is None:
            return []
        return super().get_valued_members() + [
            ValuedMember(name=station.name, kind=MemberKind.ground_station)
            for station in self.stations
        ]


class RequestStatus(str, Enum):
    """
    Outcome of a request for an image.
    """

    imaged = "imaged"
    # it has opportunities, but none leave time for it among other images
    crowded = "crowded"
    # no satellite can point at it in time
    unreachable = "unreachable"


class Image(BaseModel):
    """
    A scheduled image.
    """

    request: int = Field(..., description="Index of its request.")
    satellite: str = Field(..., description="Name of the satellite.")
    instrument: str = Field(..., description="Name of the instrument.")
    start: AwareDatetime = Field(..., description="Start of the image.")
    end: AwareDatetime = Field(..., description="End of the image.")
    roll: float = Field(..., description="Roll (degrees) that points at the target.")
    pitch: float = Field(..., description="Pitch (degrees) that points at the target.")
    off_nadir: float = Field(
        ..., description="Angle (degrees) of the view from nadir, midway."
    )
    elevation: float = Field(
        ...,
        description="Elevation (degrees) of the satellite seen from the target, midway.",
    )
    slew_angle: float = Field(
        ...,
        description="Angle (degrees) of the turn to it from the satellite's previous "
        "image, or from nadir.",
    )
    slew_time: float = Field(
        ..., description="Time (seconds) of that turn, and to settle."
    )
    commanded: Optional[AwareDatetime] = Field(
        None, description="Time the satellite received the request, by `stations`."
    )
    delivered: Optional[AwareDatetime] = Field(
        None,
        description="Time a ground station received the image (null if none did, or "
        "without `stations`).",
    )


class PrioritySummary(BaseModel):
    """
    Requests of a priority.
    """

    priority: float = Field(..., description="Priority.")
    requests: int = Field(..., description="Number of requests.")
    reachable: int = Field(
        ..., description="Number that a satellite had an opportunity to image."
    )
    imaged: int = Field(..., description="Number imaged.")
    wait: Optional[float] = Field(
        None, description="Mean time (seconds) from their onset to their image."
    )


class SatelliteTasks(BaseModel):
    """
    Work of a satellite.
    """

    satellite: str = Field(..., description="Name of the satellite.")
    opportunities: int = Field(
        ..., description="Number of opportunities to image a request."
    )
    images: int = Field(..., description="Number of images.")
    imaging_time: float = Field(..., description="Total time (seconds) imaging.")
    slew_time: float = Field(..., description="Total time (seconds) turning.")
    slew_angle: Optional[float] = Field(
        None, description="Mean angle (degrees) of its turns."
    )
    off_nadir: Optional[float] = Field(
        None, description="Mean angle (degrees) of its images from nadir."
    )


class TaskingSummary(BaseModel):
    """
    Summary of a schedule of images.
    """

    requests: int = Field(..., description="Number of requests.")
    reachable: int = Field(
        ..., description="Number that a satellite had an opportunity to image."
    )
    imaged: int = Field(..., description="Number imaged.")
    completion: float = Field(..., description="Share of requests imaged.")
    priority_share: float = Field(
        ..., description="Share of the total priority of requests that is imaged."
    )
    delivered: Optional[int] = Field(
        None, description="Number whose image was delivered, with ground stations."
    )
    wait: Optional[Distribution] = Field(
        None,
        description="Time (seconds) from the onset of a request to the end of its "
        "image, of requests imaged.",
    )
    wait_histogram: Optional[Histogram] = Field(None, description="Histogram of it.")
    response: Optional[Distribution] = Field(
        None,
        description="Time (seconds) from the onset of a request to the delivery of "
        "its image, of images delivered.",
    )
    slew_time: Optional[float] = Field(
        None, description="Mean time (seconds) of a turn to a target."
    )
    priorities: List[PrioritySummary] = Field(
        ..., description="Requests of each priority, highest first."
    )
    satellites: List[SatelliteTasks] = Field(..., description="Work of each satellite.")
    member_value: Optional[MemberValueSummary] = Field(
        None,
        description="Value of each member of the design, if measured, each by a "
        "new schedule without it.",
    )
    duration: float = Field(..., description="Analysis period (seconds).")


class TaskingAnalysisResult(AnimatedResult):
    """
    Response to provide the results of a tasking analysis.
    """

    requests: FeatureCollection = Field(
        ...,
        description="Requests (`request`, its index, `name`, `priority`, `onset`, "
        "`expires`, the number of `opportunities` to image it, and its `status`: "
        "`imaged`, `crowded`, if every opportunity was taken by other images, or "
        "`unreachable`, without one).",
    )
    images: List[Image] = Field(..., description="Images, in order of start.")
    timeline: Timeline = Field(
        ..., description="Images of requests (by index) by satellites."
    )
    opportunities: Timeline = Field(
        ..., description="Opportunities to image requests (by index) by satellites."
    )
    stations: List[GroundStation] = Field([], description="Ground stations.")
    contacts: Optional[Timeline] = Field(
        None, description="Contacts between satellites and any ground stations."
    )
    summary: TaskingSummary = Field(..., description="Summary of the schedule.")
