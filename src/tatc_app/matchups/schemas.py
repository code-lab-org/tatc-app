"""
Schema specifications for matchup analyses: when satellites observe the same
places as surface stations, weather radars, and aircraft, whose measurements
validate or complement theirs.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import timedelta
from enum import Enum
from typing import Dict, List, Optional, Tuple

from geojson_pydantic import FeatureCollection
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from tatc.schemas import RadarStation

from .. import limits
from ..analysis.metrics import Distribution, Histogram, MemberValueSummary
from ..analysis.schemas import AnimatedResult, ValuedAnalysisRequest, check_listed
from ..analysis.timeline import Timeline
from ..generation.schemas import Mask
from ..satellites import validate_views
from ..utils.schemas import CamelModel

# most waypoints of a flight
MAX_WAYPOINTS = 500


class NetworkSelection(CamelModel):
    """
    A network of surface stations or weather radars of the TAT-C catalog.
    """

    id: str = Field(
        ...,
        description="Network identifier (see `/catalog/surface-networks`).",
        examples=["asos"],
    )
    members: Optional[List[str]] = Field(
        None,
        min_length=1,
        description="Identifiers of its stations to analyze (`null` for all).",
    )


class Site(CamelModel):
    """
    A place on the surface with measurements, such as a station.
    """

    name: str = Field(..., min_length=1, description="Name of the site.")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude (degrees).")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude (degrees).")
    elevation: float = Field(
        0, allow_inf_nan=False, description="Elevation (meters) above the ellipsoid."
    )


class Waypoint(CamelModel):
    """
    A place that a flight passes.
    """

    latitude: float = Field(..., ge=-90, le=90, description="Latitude (degrees).")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude (degrees).")


class Flight(CamelModel):
    """
    A flight of an aircraft through waypoints, along the shortest paths between
    them at a constant ground speed.
    """

    name: str = Field(..., min_length=1, description="Name of the flight.")
    waypoints: List[Waypoint] = Field(
        ...,
        min_length=2,
        max_length=MAX_WAYPOINTS,
        description="Places it passes, in order.",
    )
    start: AwareDatetime = Field(..., description="Time at the first waypoint.")
    ground_speed: float = Field(
        200, gt=0, le=1000, description="Speed (meters per second) over the ground."
    )
    altitude: float = Field(
        10000,
        ge=0,
        le=50000,
        description="Altitude (meters) above the ellipsoid.",
    )
    swath_width: float = Field(
        10000,
        ge=0,
        le=1e6,
        description="Width (meters) of the ground it measures along its path: it "
        "passes the sites within half of it.",
    )

    @model_validator(mode="after")
    def validate_waypoints(self) -> "Flight":
        """
        Validates the flight goes somewhere.
        """
        if len({(p.latitude, p.longitude) for p in self.waypoints}) < 2:
            raise ValueError("A flight needs at least two different waypoints.")
        return self


class MatchupAnalysisRequest(ValuedAnalysisRequest):
    """
    User request to find the matchups of satellites: their observations of the
    places that surface stations, weather radars, and aircraft measure. Stations
    and radars measure at all times, and an aircraft where it is.
    """

    networks: List[NetworkSelection] = Field(
        [], description="Networks of the TAT-C catalog."
    )
    region: Optional[Mask] = Field(
        None,
        description="Region that limits the stations of the `networks`: a polygon, a "
        "known shape, or an ISO 3166-1 alpha-3 country code (`null` for all).",
        examples=["conus"],
    )
    sites: List[Site] = Field([], description="Other sites on the surface.")
    radars: List[RadarStation] = Field([], description="Other weather radars.")
    flights: List[Flight] = Field([], description="Flights of aircraft.")
    radar_height: float = Field(
        3000,
        ge=0,
        le=30000,
        description="Height (meters above the ellipsoid) at which to evaluate the "
        "coverage of radars, whose beams rise with distance.",
    )
    max_time_difference: timedelta = Field(
        timedelta(hours=1),
        ge=timedelta(0),
        le=timedelta(days=1),
        description="Most time (seconds, or an ISO 8601 duration) between the "
        "observation of a place by a satellite and its measurement by an aircraft.",
    )

    @model_validator(mode="after")
    def validate_platforms(self) -> "MatchupAnalysisRequest":
        """
        Validates there are platforms (within limits) to match with satellites
        whose instruments view targets.
        """
        validate_views(self.satellites)
        if not (self.networks or self.sites or self.radars or self.flights):
            raise ValueError(
                "At least one network, site, radar, or flight is required."
            )
        check_listed("sites", self.sites, limits.MAX_MATCHUP_SITES)
        check_listed("radars", self.radars, limits.MAX_MATCHUP_SITES)
        check_listed("flights", self.flights, limits.MAX_MATCHUP_FLIGHTS)
        ids = [network.id for network in self.networks]
        if len(set(ids)) < len(ids):
            raise ValueError("Each network must be listed once.")
        names = [flight.name for flight in self.flights]
        if len(set(names)) < len(names):
            raise ValueError("Flight names must be unique.")
        for flight in self.flights:
            if not self.start <= flight.start < self.end:
                raise ValueError(
                    f"The flight {flight.name} must start within the analysis period."
                )
        return self


class PlatformKind(str, Enum):
    """
    Kind of a platform that satellites match.
    """

    site = "site"
    radar = "radar"
    flight = "flight"


class Matchups(Timeline):
    """
    Matchups of satellites with sites and radars (by index).
    """

    instruments: List[str] = Field(..., description="Instrument names.")
    instrument: List[int] = Field(
        ..., description="Index of the instrument of each matchup."
    )
    elevation: List[Optional[float]] = Field(
        ...,
        description="Elevation (degrees) of the satellite seen from a site, midway "
        "through the matchup (null for radars).",
    )
    share: List[Optional[float]] = Field(
        ...,
        description="Share of the area of the coverage of a radar that the satellite "
        "observes (null for sites).",
    )


class FlightMatchup(BaseModel):
    """
    A part of the path of a flight that a satellite observes in one pass, within
    the greatest time difference.
    """

    satellite: str = Field(..., description="Name of the satellite.")
    instrument: str = Field(..., description="Name of the instrument.")
    start: AwareDatetime = Field(
        ..., description="Start of the observations of the satellite."
    )
    end: AwareDatetime = Field(..., description="End of them.")
    flight_start: AwareDatetime = Field(
        ..., description="Time of the aircraft at the first place in common."
    )
    flight_end: AwareDatetime = Field(
        ..., description="Time of the aircraft at the last place in common."
    )
    parts: List[Tuple[float, float]] = Field(
        ...,
        description="Times (seconds since the start of the analysis) of the aircraft "
        "at the ends of each part of its path in common: several if it leaves the "
        "ground that the satellite observes and returns, as in parallel lines.",
    )
    time_difference: float = Field(
        ...,
        description="Least time (seconds) between the satellite's observation of a "
        "place and the aircraft there: zero if at once.",
    )
    length: float = Field(..., description="Length (meters) of the path in common.")
    elevation: float = Field(
        ...,
        description="Elevation (degrees) of the satellite at the place closest in time.",
    )


class FlightPath(BaseModel):
    """
    The path of a flight, and what matches it.
    """

    name: str = Field(..., description="Name of the flight.")
    start: AwareDatetime = Field(..., description="Time at the first waypoint.")
    end: AwareDatetime = Field(..., description="Time at the last waypoint.")
    length: float = Field(..., description="Length (meters) of the path.")
    positions: List[float] = Field(
        ...,
        description="Positions (seconds since the start of the analysis, longitude, "
        "latitude, and altitude of each) along it.",
    )
    matchups: List[FlightMatchup] = Field(
        ..., description="Matchups with satellites, in order of start."
    )
    matched_length: float = Field(
        ..., description="Length (meters) of the path that any satellite matches."
    )
    sites: List[int] = Field(..., description="Indices of the sites it passes.")
    radars: List[int] = Field(
        ..., description="Indices of the radars whose coverage it crosses."
    )
    radar_length: float = Field(
        ..., description="Length (meters) of the path in the coverage of any radar."
    )


class GroupMatchups(BaseModel):
    """
    Matchups of the sites or radars of a network (or of those listed).
    """

    name: str = Field(..., description="Name of the network, or of the group.")
    kind: PlatformKind = Field(..., description="Kind of its platforms.")
    platforms: int = Field(..., description="Number of sites or radars.")
    matched: int = Field(..., description="Number with any matchup.")
    matchups: int = Field(..., description="Number of matchups.")
    per_day: float = Field(
        ..., description="Mean matchups of each site or radar in a day."
    )
    interval: Optional[float] = Field(
        None,
        description="Mean time (seconds) from the start of a matchup to that of the "
        "next, of sites or radars with several.",
    )


class SatelliteMatchups(BaseModel):
    """
    Matchups of a satellite.
    """

    satellite: str = Field(..., description="Name of the satellite.")
    sites: int = Field(..., description="Number of sites it matches.")
    site_matchups: int = Field(..., description="Number of matchups with sites.")
    radars: int = Field(..., description="Number of radars it matches.")
    radar_matchups: int = Field(..., description="Number of matchups with radars.")
    flights: int = Field(..., description="Number of flights it matches.")
    flight_matchups: int = Field(..., description="Number of matchups with flights.")


class MatchupSummary(BaseModel):
    """
    Summary of the matchups of satellites with other platforms.
    """

    sites: int = Field(..., description="Number of sites.")
    matched_sites: int = Field(..., description="Number with any matchup.")
    site_matchups: int = Field(..., description="Number of matchups with sites.")
    site_matchups_per_day: Optional[float] = Field(
        None, description="Mean matchups of each site in a day."
    )
    site_interval: Optional[Distribution] = Field(
        None,
        description="Time (seconds) from the start of a matchup of a site to that of "
        "the next: the mean of each site with several.",
    )
    site_interval_histogram: Optional[Histogram] = Field(
        None, description="Histogram of it."
    )
    radars: int = Field(..., description="Number of radars.")
    matched_radars: int = Field(..., description="Number with any matchup.")
    blind_radars: int = Field(
        ...,
        description="Number without any coverage at the height of the analysis, such "
        "as on a mountain above it.",
    )
    radar_matchups: int = Field(..., description="Number of matchups with radars.")
    radar_matchups_per_day: Optional[float] = Field(
        None, description="Mean matchups of each radar in a day."
    )
    radar_share: Optional[float] = Field(
        None,
        description="Mean share of the coverage of a radar observed in a matchup.",
    )
    flights: int = Field(..., description="Number of flights.")
    matched_flights: int = Field(..., description="Number with any matchup.")
    flight_matchups: int = Field(..., description="Number of matchups with flights.")
    flight_share: Optional[float] = Field(
        None, description="Share of the length of flights that satellites match."
    )
    groups: List[GroupMatchups] = Field(
        ..., description="Matchups of each network, and of other sites and radars."
    )
    satellites: List[SatelliteMatchups] = Field(
        ..., description="Matchups of each satellite."
    )
    member_value: Optional[MemberValueSummary] = Field(
        None, description="Value of each member of the design, if measured."
    )
    duration: float = Field(..., description="Analysis period (seconds).")


class MatchupAnalysisResult(AnimatedResult):
    """
    Response to provide the results of a matchup analysis.
    """

    points: FeatureCollection = Field(
        ...,
        description="Sites, followed by radars (`name`, `station`, its identifier in "
        "the catalog if any, `group`, `kind`, the number of `matchups` and of the "
        "`satellites` in them, the `first`, and the mean `interval` in seconds from "
        "one to the next).",
    )
    cells: FeatureCollection = Field(
        ...,
        description="Coverage of radars at the height of the analysis (`cell_id`, "
        "`name`, `matchups`, `interval`, and the mean `share` of it observed in a "
        "matchup).",
    )
    cell_targets: Dict[str, List[int]] = Field(
        {}, description="Index in `points` of the radar of each `cell_id`."
    )
    timeline: Matchups = Field(
        ..., description="Matchups with sites and radars (in the order of `points`)."
    )
    flights: List[FlightPath] = Field(
        [], description="Flights, and their matchups with satellites."
    )
    max_time_difference: float = Field(
        ..., description="Greatest time (seconds) of a matchup with an aircraft."
    )
    summary: MatchupSummary = Field(..., description="Summary of the matchups.")
