"""
Schema specifications for latency analysis endpoints.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import math
from datetime import timedelta
from typing import Dict, List, Literal, Optional

from geojson_pydantic import FeatureCollection
from pydantic import Field, field_validator, model_validator
from tatc.analysis import is_data_flow_modeled
from tatc.schemas import Crosslinks, DataFlow, GroundStation, Instrument, Relay

from .. import limits
from ..analysis.metrics import MemberKind
from ..analysis.schemas import (
    AnimatedResult,
    EventResponseOptions,
    PointsCellsAnalysisRequest,
    ValuedMember,
)
from ..analysis.timeline import Timeline
from ..analysis.tracks import OrbitTracks
from ..utils.schemas import CamelModel
from .flow import can_send_data
from .summary import LatencySummary


class DataFlowOptions(CamelModel):
    """
    Options to analyze latency through the flow of data (see
    :func:`tatc.analysis.compute_data_flow`), rather than by the timing of
    contacts alone. Each satellite generates data (at the rate of its
    `communications`, or that of its instruments), stores them (in the `storage`
    of its `resources`), and sends them, first in, first out, at the rate of its
    transmitters (or the `downlink_rate` of its `resources`), over links that
    take the antennas of ground stations and relays.
    """

    step: timedelta = Field(
        timedelta(seconds=30),
        ge=timedelta(seconds=1),
        description="Step (seconds, or an ISO 8601 duration) of the grid of time "
        "on which links are scheduled: the accuracy of times.",
    )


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
        "`end` of that contact, at the `next` contact, or `immediate`. With "
        "a `data_flow`, data are sent as they are generated (`immediate`), or "
        "recorded and played back at the `end` of the contact.",
    )
    data_flow: Optional[DataFlowOptions] = Field(
        None,
        description="Options to analyze latency through the flow of data, given "
        "the data rates and storage of satellites and the antennas of ground "
        "stations and relays (`null` for the timing of contacts alone, as if data "
        "were sent at once).",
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

    @model_validator(mode="after")
    def validate_data_flow(self) -> "LatencyAnalysisRequest":
        """
        Validates the options that a data flow supports, and that every satellite
        generates data and can send them.
        """
        if self.data_flow is None:
            return self
        if self.crosslinks is not None:
            raise ValueError(
                "Data volumes cannot be analyzed with crosslinks between satellites."
            )
        if self.during_contact == "next":
            raise ValueError(
                "Data volumes cannot be analyzed with downlinks at the next contact: "
                "choose the end of the contact, or immediately."
            )
        if self.onboard_processing >= self.end - self.start:
            raise ValueError("Onboard processing must be shorter than the analysis.")
        members = self.get_members()
        # (the value of each member takes a data flow without it)
        valued = len(self.get_valued_members())
        samples = (
            len(members)
            * math.ceil((self.end - self.start) / self.data_flow.step)
            * (1 + valued)
        )
        if samples > limits.MAX_FLOW_SAMPLES:
            raise ValueError(
                f"Too many time steps to analyze data volumes: {samples:,} for all "
                "satellites"
                + (f" in {1 + valued} data flows" if valued else "")
                + f" (at most {limits.MAX_FLOW_SAMPLES:,}). Use a longer time step or "
                "a shorter period"
                + (
                    ", or do not measure the value of each member (or only that of "
                    "whole constellations)."
                    if valued
                    else "."
                )
            )
        for problem, names in (
            (
                "Satellites need a data rate and a downlink rate to analyze data "
                "volumes",
                [m.name for m in members if not is_data_flow_modeled(m)],
            ),
            (
                "No ground station or relay receives the transmitters (or bands) of "
                "satellites",
                [
                    m.name
                    for m in members
                    if not can_send_data(m, self.stations, self.relays)
                ],
            ),
        ):
            if names:
                more = f", and {len(names) - 5} more" if len(names) > 5 else ""
                raise ValueError(f"{problem}: {', '.join(names[:5])}{more}.")
        return self

    def get_data_flow(self) -> Optional[DataFlow]:
        """
        Gets the options of the data flow to analyze, if any.
        """
        if self.data_flow is None:
            return None
        return DataFlow(
            step=self.data_flow.step,
            streaming=self.during_contact == "immediate",
            strict=True,
        )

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
    links: Optional[Timeline] = Field(
        None,
        description="Links taken from satellites to ground stations during their "
        "contacts, with a data flow.",
    )
    relay_links: Optional[Timeline] = Field(
        None,
        description="Links taken from satellites to relay satellites (the "
        "targets), with a data flow and any relays.",
    )
    stations: List[GroundStation] = Field(..., description="Ground stations.")
    cell_targets: Dict[str, List[int]] = Field(
        {}, description="Indices of the points within each cell, by `cell_id`."
    )
    summary: Optional[LatencySummary] = Field(
        None, description="Summary of data latency over the points."
    )
