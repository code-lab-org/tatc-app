"""
Schemas to size the spacecraft of a design.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator
from tatc.sizing import DeltaVBudget, SizedPowerSystem, SpacecraftSizing
from tatc.utils import SolarActivityHistory, SolarCycle

from ..satellites import SpaceSystem, SpaceSystemInput
from ..utils.schemas import CamelModel

MAX_YEARS = 100
"""The longest design life, and time limit of disposal (years), which bound the
work of a request."""

MIN_CYCLE_YEARS = 1
"""The shortest period of a solar cycle (years), by which steps of the decay of
an orbit are sized."""

LIFETIME_LIMIT = 200
"""The longest orbit lifetime (years) that is computed."""


def check_design_life(system: SpaceSystem) -> SpaceSystem:
    """
    Checks the design life of a satellite or constellation is not too long to
    analyze.

    Raises:
        ValueError: if it is too long.
    """
    life = system.resources and system.resources.design_life
    if life and life > MAX_YEARS:
        raise ValueError(
            f"The design life of '{system.name}' must be at most {MAX_YEARS} years."
        )
    return system


class SizingOptions(CamelModel):
    """
    Options to size spacecraft.
    """

    assumptions: SpacecraftSizing = Field(
        SpacecraftSizing(),
        description="Assumptions common to all spacecraft: values that their own "
        "resources do not give, solar activity, and the rule of their disposal "
        "(see `tatc.sizing.SpacecraftSizing`).",
    )
    start: Optional[datetime] = Field(
        None,
        description="Start of the life of the spacecraft (UTC if without a time "
        "zone), or `null` for the epoch of each orbit.",
    )

    @field_validator("start")
    @classmethod
    def set_time_zone(cls, start: Optional[datetime]) -> Optional[datetime]:
        """
        Sets the time zone of a start without one to UTC.
        """
        if start is not None and start.utcoffset() is None:
            return start.replace(tzinfo=timezone.utc)
        return start

    @field_validator("assumptions")
    @classmethod
    def validate_assumptions(cls, assumptions: SpacecraftSizing) -> SpacecraftSizing:
        """
        Validates the assumptions are not too long to analyze.
        """
        if assumptions.design_life and assumptions.design_life > MAX_YEARS:
            raise ValueError(f"The design life must be at most {MAX_YEARS} years.")
        if assumptions.disposal and assumptions.disposal.limit > MAX_YEARS:
            raise ValueError(
                f"The time limit of disposal must be at most {MAX_YEARS} years."
            )
        activity = assumptions.activity
        if isinstance(activity, SolarActivityHistory):
            raise ValueError(
                "Histories of solar activity are not supported: give a level or a "
                "solar cycle."
            )
        if isinstance(activity, SolarCycle) and activity.period < MIN_CYCLE_YEARS:
            raise ValueError(
                f"The period of a solar cycle must be at least {MIN_CYCLE_YEARS} year."
            )
        return assumptions


class SizingRequest(SizingOptions):
    """
    Request to size the spacecraft of satellites and constellations.
    """

    satellites: List[SpaceSystemInput] = Field(
        ...,
        min_length=1,
        description="Satellites and constellations, whose `resources` (and those "
        "of their instruments) give what is known of their spacecraft.",
    )

    @field_validator("satellites")
    @classmethod
    def validate_design_lives(
        cls, satellites: List[SpaceSystemInput]
    ) -> List[SpaceSystemInput]:
        """
        Validates the design lives of satellites are not too long to analyze.
        """
        return [check_design_life(system) for system in satellites]


class OrbitLifetime(BaseModel):
    """
    Lifetime of an orbit without propulsion, until drag brings it down, from the
    start of the life of a spacecraft at its dry mass. Each is `null` if longer
    than 200 years.
    """

    expected: Optional[float] = Field(
        ..., description="Lifetime (years) at the solar activity assumed."
    )
    low_activity: Optional[float] = Field(
        ..., description="Lifetime (years) if solar activity stayed low."
    )
    high_activity: Optional[float] = Field(
        ..., description="Lifetime (years) if solar activity stayed high."
    )


class SpacecraftSize(BaseModel):
    """
    Size of a spacecraft (of each member of a constellation).
    """

    dry_mass: float = Field(..., description="Mass (kg) without propellant.")
    propellant_mass: float = Field(
        ..., description="Mass (kg) of the propellant its velocity budget needs."
    )
    launch_mass: float = Field(
        ..., description="Mass (kg) at launch: as given, or with its propellant."
    )
    design_life: float = Field(..., description="Design life (years).")
    ballistic_coefficient: float = Field(
        ..., description="Ballistic coefficient (kg/m^2) at the dry mass."
    )
    lifetime: OrbitLifetime = Field(
        ..., description="Lifetime of its orbit without propulsion."
    )
    budget: Optional[DeltaVBudget] = Field(
        None, description="Velocity budget (m/s), or `null` without propulsion."
    )
    power: Optional[float] = Field(None, description="Power (W), if known.")
    payload_power: Optional[float] = Field(
        None, description="Power (W) of its instruments, if known."
    )
    propulsion_power: Optional[float] = Field(
        None, description="Power (W) of its electric thrusters, if any."
    )
    power_system: Optional[SizedPowerSystem] = Field(
        None, description="Solar arrays and battery, if assumptions size them."
    )
    collision_probability: Optional[float] = Field(
        None,
        description="Probability of a collision with debris over the life (of any "
        "member), if assumptions give a flux of debris.",
    )
    violations: Dict[str, float] = Field(
        ...,
        description="Constraints it violates, with the amount relative to the "
        "constraint: `decay` (its orbit decays within its life), `disposal` (its "
        "orbit outlasts the time limit after its life), `power` (its instruments "
        "and thrusters use more than its power), `mass` (its dry mass exceeds its "
        "launch mass), and `propellant` (its launch mass cannot hold it).",
    )


class SystemSize(BaseModel):
    """
    Size of the spacecraft of a satellite or constellation, or why it has none.
    """

    name: str = Field(..., description="Name of the satellite or constellation.")
    members: int = Field(..., description="Number of satellites.")
    altitude: float = Field(
        ..., description="Mean altitude (meters) above the mean Earth radius."
    )
    size: Optional[SpacecraftSize] = Field(
        None, description="Size of each spacecraft, or `null` with a problem."
    )
    missing: List[str] = Field(
        [],
        description="Values needed that neither its resources nor the assumptions "
        "give.",
    )
    problem: Optional[str] = Field(
        None, description="Why the spacecraft cannot be sized, if it cannot."
    )
