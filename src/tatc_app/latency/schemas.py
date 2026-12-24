"""
Schema specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import timedelta
from typing import Dict, List, Literal, Optional

from geojson_pydantic import FeatureCollection
from pydantic import Field, field_validator, model_validator
from tatc.schemas import Crosslinks, GroundStation, Instrument, Relay

from .. import limits
from ..analysis.schemas import (
    AnimatedResult,
    EventResponseOptions,
    PointsCellsAnalysisRequest,
    ValuedMember,
)
from ..analysis.summary import LatencySummary, MemberKind
from ..analysis.timeline import Timeline
from ..analysis.tracks import OrbitTracks


class LatencyAnalysisRequest(PointsCellsAnalysisRequest):
    """
    User request to perform latency analysis.
    """

    stations: List[GroundStation] = Field(
        [],
        description="Ground stations to which observations can be downlinked "
        "(at least one, unless there are `relays`).",
    )
    relays: List[Relay] = Field(
        [],
        description="Data relays (such as constellations of geostationary relay "
        "satellites) through which observations can be downlinked. Without its own "
        "`ground_stations`, a relay's satellites are always in contact with the "
        "ground.",
    )
    crosslinks: Optional[Crosslinks] = Field(
        None,
        description="Crosslinks between the satellites analyzed, through which "
        "the data of an observation are forwarded to the satellite that can "
        "downlink them first (`null` for none: each satellite downlinks its own "
        "observations).",
    )
    onboard_processing: timedelta = Field(
        timedelta(0),
        ge=timedelta(0),
        description="Time (seconds, or an ISO 8601 duration) after an observation "
        "until its data are ready to send.",
    )
    processing: timedelta = Field(
        timedelta(0),
        ge=timedelta(0),
        description="Time (seconds, or an ISO 8601 duration) after a downlink "
        "until the data are available, such as to process them into a product: "
        "part of the latency.",
    )
    during_contact: Literal["next", "end", "immediate"] = Field(
        "end",
        description="Downlink of an observation made during a contact: at the "
        "`end` of that contact, at the `next` contact, or `immediate`.",
    )
    event_response: Optional[EventResponseOptions] = Field(
        None,
        description="Options to also assess the response to events: the time from "
        "the onset of an event at a point to the earliest delivery of an "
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

    @field_validator("relays")
    @classmethod
    def validate_relays(cls, relays: List[Relay]) -> List[Relay]:
        """
        Validates the names of relays, and of their satellites, are unique, and
        the number of their satellites. Relay satellites do not observe, so
        their instruments are replaced with the default.
        """
        names = [relay.name for relay in relays]
        if len(set(names)) < len(names):
            raise ValueError("Relay names must be unique.")
        satellites = [s.name for relay in relays for s in relay.satellites]
        if len(set(satellites)) < len(satellites):
            raise ValueError("The names of relay satellites must be unique.")
        if len(satellites) > limits.MAX_LINKED_SATELLITES:
            raise ValueError(
                f"Too many relay satellites: {len(satellites):,} "
                f"(at most {limits.MAX_LINKED_SATELLITES:,})."
            )
        instruments = [Instrument(name="Default")]
        return [
            relay.model_copy(
                update={
                    "satellites": [
                        satellite.model_copy(update={"instruments": instruments})
                        for satellite in relay.satellites
                    ]
                }
            )
            for relay in relays
        ]

    @model_validator(mode="after")
    def validate_links(self) -> "LatencyAnalysisRequest":
        """
        Validates there is a way to the ground, and the satellites that
        crosslinks join.
        """
        if not self.stations and not self.relays:
            raise ValueError("At least one ground station or relay is required.")
        if self.crosslinks is not None:
            count = len(self.get_members())
            if count > limits.MAX_LINKED_SATELLITES:
                raise ValueError(
                    f"Too many satellites with crosslinks: {count:,} "
                    f"(at most {limits.MAX_LINKED_SATELLITES:,})."
                )
            unknown = {
                name for pair in self.crosslinks.pairs or [] for name in pair
            } - set(self.get_member_systems())
            if unknown:
                raise ValueError(
                    "Unknown satellites of crosslinks: "
                    + ", ".join(sorted(unknown))
                    + "."
                )
        return self

    def get_valued_members(self) -> List[ValuedMember]:
        """
        Gets the members of the design whose value to measure.

        Returns:
            List[ValuedMember]: The satellites (or constellations), ground
                stations, and relays, none if not requested.
        """
        if self.member_value is None:
            return []
        return [
            *super().get_valued_members(),
            *(
                ValuedMember(name=station.name, kind=MemberKind.ground_station)
                for station in self.stations
            ),
            *(
                ValuedMember(name=relay.name, kind=MemberKind.relay)
                for relay in self.relays
            ),
        ]

    def get_crosslinks(self) -> Optional[Crosslinks]:
        """
        Gets the crosslinks between the satellites to analyze (without the
        pairs of any excluded members).

        Returns:
            Optional[Crosslinks]: The crosslinks, if any.
        """
        if self.crosslinks is None:
            return None
        members = {member.name for member in self.get_members()}
        return self.crosslinks.without_satellites(
            set(self.get_member_systems()) - members
        )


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
    relay_contacts: Optional[Timeline] = Field(
        None,
        description="Contacts between satellites and relay satellites (the "
        "targets), with any relays.",
    )
    relay_tracks: Optional[OrbitTracks] = Field(
        None, description="Orbit tracks of relay satellites, with any relays."
    )
    crosslinks: Optional[Timeline] = Field(
        None,
        description="Crosslinks between satellites (each pair once, as a "
        "target and a member), if requested.",
    )
    stations: List[GroundStation] = Field(..., description="Ground stations.")
    cell_targets: Dict[str, List[int]] = Field(
        {}, description="Indices of the points within each cell, by `cell_id`."
    )
    summary: Optional[LatencySummary] = Field(
        None, description="Summary of data latency over the points."
    )
