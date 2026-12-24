"""
Shared schemas and utilities for space-domain platforms (satellites and
constellations).

The accepted platform types mirror the space objects of the `tatc` library
(`tatc.schemas.AllSpaceObjects`): `Satellite`, `WalkerConstellation`,
`TrainConstellation`, `CommonGroundTrackConstellation`, `MOGConstellation`,
and `SOCConstellation`. Each accepts every orbit type of
`tatc.schemas.AllOrbits` (including two line elements, `{"type": "tle",
"tle": [line1, line2]}`), except the last two, whose orbits are circular, and
every instrument type of `tatc.schemas.AllInstruments` other than sounders (limb sounders, and radio
occultation and GNSS reflectometry receivers, which have no view of targets to
analyze), and attitude, subject to the library's own validation. A request
without a `type` is treated as a `Satellite`.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from typing import Annotated, Any, Iterable, List, Union

from pydantic import AfterValidator, Discriminator, Tag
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
# of the views of instruments raise errors for them
SOUNDERS = (LimbSounder, OccultationReceiver, ReflectometryReceiver)


def _check_instruments(system: SpaceSystem) -> SpaceSystem:
    """
    Checks that a satellite or constellation carries no sounders.

    Raises:
        ValueError: If any instrument is a sounder.
    """
    sounders = [i.name for i in system.instruments if isinstance(i, SOUNDERS)]
    if sounders:
        raise ValueError(
            f"'{system.name}' carries sounders, which this application does not "
            f"analyze: {', '.join(sounders)}. Remove limb, occultation, and "
            "reflectometry instruments."
        )
    return system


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
    AfterValidator(_check_instruments),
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
