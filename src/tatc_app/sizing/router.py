"""
Router specifications for the endpoint to size the spacecraft of a design: a
first check that its satellites are feasible. It responds at once, as sizing
takes milliseconds.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import math
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter
from tatc.constants import EARTH_MEAN_RADIUS
from tatc.schemas import SpacecraftResources
from tatc.sizing import SizedSpacecraft, SpacecraftSizing, size_spacecraft
from tatc.utils import compute_orbit_lifetime

from ..satellites import SpaceSystem, generate_members
from .schemas import (
    LIFETIME_LIMIT,
    OrbitLifetime,
    SizingRequest,
    SpacecraftSize,
    SystemSize,
)

router = APIRouter()


def find_missing(system: SpaceSystem, assumptions: SpacecraftSizing) -> List[str]:
    """
    Finds the values that sizing a spacecraft needs, but that neither its
    resources nor the assumptions give.

    Args:
        system (SpaceSystem): The satellite or constellation.
        assumptions (tatc.sizing.SpacecraftSizing): The assumptions.

    Returns:
        List[str]: The names of the values.
    """
    given = system.resources or SpacecraftResources()
    payload = system.get_payload_resources()

    def is_known(name: str, payload_value: Optional[float], fraction: str) -> bool:
        return (
            getattr(given, name) is not None
            or getattr(assumptions, name) is not None
            or bool(payload_value and getattr(assumptions, fraction))
        )

    missing = []
    if not is_known("dry_mass", payload.mass, "payload_mass_fraction"):
        missing.append("dry mass")
    if given.design_life is None and assumptions.design_life is None:
        missing.append("design life")
    if (
        given.drag_area is None
        and assumptions.drag_area is None
        and assumptions.ballistic_coefficient is None
    ):
        missing.append("drag area")
    if assumptions.power_system is not None and not is_known(
        "power", payload.power, "payload_power_fraction"
    ):
        missing.append("power")
    return missing


def _limit_lifetime(years: float) -> Optional[float]:
    return years if years <= LIFETIME_LIMIT else None


def _compute_lifetime(system: SpaceSystem, sized: SizedSpacecraft) -> OrbitLifetime:
    """
    Computes the lifetime of the orbit of a sized spacecraft, and those at low
    and high solar activity, between which it is most uncertain.
    """
    orbit = system.orbit

    def compute(activity: str) -> Optional[float]:
        return _limit_lifetime(
            compute_orbit_lifetime(
                orbit.get_semimajor_axis(),
                orbit.get_eccentricity(),
                orbit.get_inclination(),
                sized.ballistic_coefficient,
                activity=activity,
                horizon=LIFETIME_LIMIT,
            )
        )

    return OrbitLifetime(
        expected=_limit_lifetime(sized.lifetime),
        low_activity=compute("low"),
        high_activity=compute("high"),
    )


def size_system(
    system: SpaceSystem, assumptions: SpacecraftSizing, start: Optional[datetime]
) -> SystemSize:
    """
    Sizes the spacecraft of a satellite, or each of a constellation.

    Args:
        system (SpaceSystem): The satellite or constellation.
        assumptions (tatc.sizing.SpacecraftSizing): The assumptions.
        start (Optional[datetime.datetime]): The start of its life, or `None` for
            the epoch of its orbit.

    Returns:
        SystemSize: The size, or the values missing or problem to size it.
    """
    result = SystemSize(
        name=system.name,
        members=len(generate_members(system)),
        altitude=system.orbit.get_semimajor_axis() - EARTH_MEAN_RADIUS,
        missing=find_missing(system, assumptions),
    )
    if result.missing:
        return result
    try:
        sized = size_spacecraft(system, assumptions, start=start)
        result.size = SpacecraftSize(
            **sized.resources.model_dump(
                include={"dry_mass", "launch_mass", "design_life", "power"}
            ),
            propellant_mass=sized.propellant_mass,
            ballistic_coefficient=sized.ballistic_coefficient,
            lifetime=_compute_lifetime(system, sized),
            budget=sized.budget,
            payload_power=sized.payload_power,
            propulsion_power=sized.propulsion_power,
            power_system=sized.power_system,
            collision_probability=sized.collision_probability,
            violations={
                name: excess if math.isfinite(excess) else 1.0
                for name, excess in sized.violations.items()
            },
        )
    except ValueError as exc:
        # (such as an orbit that sizing does not model)
        message = str(exc)
        result.problem = message[:1].upper() + message[1:]
    return result


@router.post("/spacecraft", response_model=List[SystemSize])
def size_design(request: SizingRequest):
    """
    Endpoint to size the spacecraft of satellites and constellations for their
    orbits and lives: their propellant and launch mass, the lifetimes of their
    orbits, their power, and the constraints they violate. A spacecraft that
    cannot be sized has the values it is missing, or the problem, instead.

    Args:
        request (SizingRequest): The satellites and assumptions.

    Returns:
        List[SystemSize]: The size of the spacecraft of each satellite or
            constellation.
    """
    return [
        size_system(system, request.assumptions, request.start)
        for system in request.satellites
    ]
