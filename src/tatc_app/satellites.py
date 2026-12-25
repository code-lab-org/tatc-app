"""
Shared schemas and utilities for space-domain platforms (satellites and
constellations).

The accepted platform types mirror the space objects of the `tatc` library
(`tatc.schemas.AllSpaceObjects`): `Satellite`, `WalkerConstellation`,
`TrainConstellation`, `CommonGroundTrackConstellation`, `MOGConstellation`,
and `SOCConstellation`. Each accepts every orbit type of
`tatc.schemas.AllOrbits` (including two line elements, `{"type": "tle",
"tle": [line1, line2]}`), except the last two, whose orbits are circular, and
every instrument type of `tatc.schemas.AllInstruments`, and attitude, subject to
the library's own validation. A request without a `type` is treated as a
`Satellite`.

Sounders (limb sounders, and radio occultation and GNSS reflectometry receivers)
have no view of targets: analyses of views skip them, and those of soundings
(`tatc_app.soundings`) skip other instruments.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from typing import Annotated, Any, Iterable, List, Optional, Union

from pydantic import Discriminator, Tag
from tatc.schemas import (
    CommonGroundTrackConstellation,
    LimbSounder,
    MOGConstellation,
    OccultationReceiver,
    ReflectometryReceiver,
    Satellite,
    SOCConstellation,
    TrainConstellation,
    WalkerConstellation,
)


def _get_space_system_type(value: Any) -> str:
    """
    Gets the type discriminator of a space system, defaulting to `satellite`.
    """
    if isinstance(value, dict):
        return value.get("type") or "satellite"
    return getattr(value, "type", None) or "satellite"


SpaceSystem = Union[
    Satellite,
    WalkerConstellation,
    TrainConstellation,
    CommonGroundTrackConstellation,
    MOGConstellation,
    SOCConstellation,
]

# instruments whose soundings TAT-C analyzes with other methods: the analyses
# of the views of instruments skip them, or raise errors if given one
SOUNDERS = (LimbSounder, OccultationReceiver, ReflectometryReceiver)


def is_sounder(instrument: Any) -> bool:
    """
    Checks whether an instrument is a sounder, which has no view of targets.
    """
    return isinstance(instrument, SOUNDERS)


def validate_views(systems: Iterable[SpaceSystem], index: Optional[int] = None) -> None:
    """
    Validates that each satellite or constellation has an instrument with a view
    of targets to analyze (rather than only sounders).

    Args:
        systems (Iterable[SpaceSystem]): The satellites and constellations.
        index (Optional[int]): The (valid) index of the instrument to analyze, or
            `None` for all.

    Raises:
        ValueError: If any instrument to analyze of a system is a sounder, or all
            are if analyzing every instrument.
    """
    names = [
        system.name
        for system in systems
        if system.instruments
        and all(
            is_sounder(instrument)
            for instrument in (
                system.instruments if index is None else [system.instruments[index]]
            )
        )
    ]
    if names:
        raise ValueError(
            "This analysis needs instruments that view targets, not sounders "
            "(limb, occultation, or reflectometry instruments), whose soundings "
            f"have their own analysis. Only sounders on: {', '.join(names)}."
        )


SpaceSystemInput = Annotated[
    Union[
        Annotated[Satellite, Tag("satellite")],
        Annotated[WalkerConstellation, Tag("walker")],
        Annotated[TrainConstellation, Tag("train")],
        Annotated[CommonGroundTrackConstellation, Tag("common_ground_track")],
        Annotated[MOGConstellation, Tag("mog")],
        Annotated[SOCConstellation, Tag("soc")],
    ],
    Discriminator(_get_space_system_type),
]


def generate_members(system: SpaceSystem) -> List[Satellite]:
    """
    Expands a satellite or constellation into its member satellites. A plain
    satellite is its own sole member.

    Args:
        system (SpaceSystem): The satellite or constellation.

    Returns:
        List[Satellite]: The member satellites.
    """
    if isinstance(system, Satellite):
        return [system]
    return system.generate_members()


def expand_members(systems: Iterable[SpaceSystem]) -> List[Satellite]:
    """
    Expands satellites and constellations into the list of their member
    satellites, in a stable order, checking that member names are unique (as
    required by analyses that identify observations by satellite name).

    Args:
        systems (Iterable[SpaceSystem]): The satellites and constellations.

    Raises:
        ValueError: If two members share a name.

    Returns:
        List[Satellite]: The member satellites.
    """
    return check_unique_names(
        [member for system in systems for member in generate_members(system)]
    )


def check_unique_names(members: List[Satellite]) -> List[Satellite]:
    """
    Checks that member satellites have unique names (as required by analyses
    that identify observations by satellite name).

    Args:
        members (List[Satellite]): The member satellites.

    Raises:
        ValueError: If two members share a name.

    Returns:
        List[Satellite]: The member satellites.
    """
    names = set()
    for member in members:
        if member.name in names:
            raise ValueError(
                f"Duplicate satellite name '{member.name}': each satellite "
                "and constellation member must have a unique name."
            )
        names.add(member.name)
    return members


def validate_instrument_index(systems: Iterable[SpaceSystem], index: Any) -> None:
    """
    Validates an instrument index is in bounds for each satellite or
    constellation.

    Args:
        systems (Iterable[SpaceSystem]): The satellites and constellations.
        index (Optional[int]): The instrument index, or `None` for all.

    Raises:
        ValueError: if the index is out of bounds for any system.
    """
    if index is None:
        return
    for system in systems:
        if index >= len(system.instruments):
            raise ValueError(
                f"Instrument index {index} out of bounds for '{system.name}' "
                f"({len(system.instruments)} instrument(s))."
            )
