"""
Sizes and costs of the designs of a sweep.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime
from typing import Dict, List, NamedTuple, Optional

from tatc.schemas import MOGConstellation, SpacecraftResources, TrainConstellation
from tatc.sizing import SpacecraftSizing
from tatc.tradespace import (
    CostModel,
    DeploymentSchedule,
    LaunchCost,
    OperationsCost,
    SatelliteCost,
)

# (the base of other layouts, which `tatc.tradespace` does not export)
from tatc.tradespace.missions.constellations import Layout, Plane

from ..satellites import SpaceSystem, generate_members
from ..sizing.size import size_system
from .schemas import DesignCost, DesignSize, SweepCosts


class SystemLayout(Layout):  # pylint: disable=abstract-method
    """
    The orbit planes of a satellite or constellation, for its deployment (which
    does not need their orbits).
    """

    def __init__(self, sizes: List[int]):
        self.sizes = sizes

    def planes(self) -> List[Plane]:
        return [Plane(size) for size in self.sizes]


class Spacecraft(NamedTuple):
    """
    What is known of the spacecraft of a satellite or constellation: its mass (kg)
    and design life (years).
    """

    planes: List[int]
    dry_mass: Optional[float]
    launch_mass: Optional[float]
    design_life: Optional[float]


def get_plane_sizes(system: SpaceSystem) -> List[int]:
    """
    Gets the number of satellites of each orbit plane of a satellite or
    constellation. Those of a train or a mutual orbiting group are one plane:
    their orbits differ, but by little, as they fly together.

    Args:
        system (SpaceSystem): The satellite or constellation.

    Returns:
        List[int]: The number of satellites of each plane.
    """
    members = generate_members(system)
    if isinstance(system, (TrainConstellation, MOGConstellation)):
        return [len(members)]
    sizes: Dict[float, int] = {}
    for member in members:
        node = member.orbit.get_right_ascension_ascending_node()
        # (nodes of 0 and 360 degrees are the same)
        key = round(node, 4) % 360
        sizes[key] = sizes.get(key, 0) + 1
    return list(sizes.values())


def price_design(spacecraft: Dict[str, Spacecraft], costs: SweepCosts) -> DesignCost:
    """
    Estimates the cost of the satellites and constellations of a design, with
    the cost model of TAT-C. They are built and launched at once, one plane a
    launch or more, and replaced at the end of their design lives.

    Args:
        spacecraft (Dict[str, Spacecraft]): The spacecraft of each satellite or
            constellation, by name.
        costs (SweepCosts): The costs.

    Raises:
        ValueError: if a satellite exceeds the mass of a launch.

    Returns:
        DesignCost: The cost.
    """
    schedule = DeploymentSchedule(
        years=costs.mission_years,
        design_life={name: s.design_life for name, s in spacecraft.items()},
        launch_capacity=costs.satellites_per_launch,
        launch_mass_capacity=costs.mass_per_launch,
    )
    deployment = schedule.plan(
        {name: SystemLayout(s.planes) for name, s in spacecraft.items()},
        masses=(
            {name: s.launch_mass for name, s in spacecraft.items()}
            if costs.needs_launch_mass
            else None
        ),
    )
    model = CostModel(
        satellites={
            name: SatelliteCost(
                development=costs.development
                + costs.development_per_kg * (s.dry_mass or 0),
                first_unit=costs.first_unit
                + costs.first_unit_per_kg * (s.dry_mass or 0),
                learning_rate=costs.learning_rate,
            )
            for name, s in spacecraft.items()
        },
        launch=LaunchCost(
            costs.per_launch, costs.launch_per_satellite, costs.launch_per_kg
        ),
        operations=OperationsCost(
            costs.operations_per_year, costs.operations_per_satellite_year
        ),
    )
    estimate = model.estimate(deployment)
    return DesignCost(
        total=estimate.total,
        development=estimate.development,
        production=estimate.production,
        launch=estimate.launch,
        operations=estimate.operations,
        units=sum(estimate.units.values()),
        launches=estimate.launches,
    )


def _find_missing_costs(
    spacecraft: Dict[str, Spacecraft], costs: SweepCosts
) -> List[str]:
    """
    Finds the masses that the costs of spacecraft need but are not known.
    """
    return [
        f"The cost needs the {kind} of '{name}'."
        for name, s in spacecraft.items()
        for kind, needed, mass in (
            ("dry mass", costs.needs_dry_mass, s.dry_mass),
            ("launch mass", costs.needs_launch_mass, s.launch_mass),
        )
        if needed and mass is None
    ]


def size_design(
    systems: List[SpaceSystem],
    assumptions: SpacecraftSizing,
    start: Optional[datetime],
    costs: Optional[SweepCosts],
) -> DesignSize:
    """
    Sizes, and prices if requested, the satellites and constellations of a design.

    Args:
        systems (List[SpaceSystem]): The satellites and constellations.
        assumptions (tatc.sizing.SpacecraftSizing): The assumptions to size them.
        start (Optional[datetime.datetime]): The start of their life, or `None`
            for the epochs of their orbits.
        costs (Optional[SweepCosts]): The costs, or `None`.

    Returns:
        DesignSize: The sizes and cost, with notes on those not known.
    """
    spacecraft: Dict[str, Spacecraft] = {}
    result = DesignSize(planes=0)
    for system in systems:
        sized = size_system(system, assumptions, start)
        given = system.resources or SpacecraftResources()
        if sized.size is not None:
            known = sized.size
            if known.violations:
                result.violations[system.name] = sorted(known.violations)
        else:
            known = given
            reason = sized.problem or f"needs its {', '.join(sized.missing)}."
            result.notes.append(f"The size of '{system.name}': {reason}")
        spacecraft[system.name] = Spacecraft(
            get_plane_sizes(system),
            known.dry_mass or assumptions.dry_mass,
            known.launch_mass,
            known.design_life or assumptions.design_life,
        )
    result.planes = sum(len(s.planes) for s in spacecraft.values())
    for field in ("dry_mass", "launch_mass"):
        masses = [
            None if getattr(s, field) is None else getattr(s, field) * sum(s.planes)
            for s in spacecraft.values()
        ]
        if None not in masses:
            setattr(result, field, sum(masses))
    if costs is None:
        return result
    missing = _find_missing_costs(spacecraft, costs)
    if missing:
        result.notes.extend(missing)
        return result
    try:
        result.cost = price_design(spacecraft, costs)
    except ValueError as exc:
        result.notes.append(f"The cost: {exc}.")
    return result
