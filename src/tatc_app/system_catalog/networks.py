"""
Ground station networks and data relays of the TAT-C system catalog
(`tatc.catalog`), which downlink observations in latency analyses.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from __future__ import annotations

import functools
from datetime import date

from pydantic import BaseModel, Field
from tatc.catalog import GroundNetwork, SatelliteSystem, list_systems
from tatc.schemas import Relay
from tatc.schemas.communication import StationCommunications

RELAY_NETWORKS = ("nasa_space_network",)
"""Networks whose terminals receive data through relay satellites, rather than
from the satellites that observe (see `list_relays`)."""

RELAY_SERVICE = "single_access"
"""Service of relays whose antennas carry the data of missions."""

GROUP_NAMES = {
    "all": "All",
    "goes": "GOES",
    "jpss": "JPSS",
    "jpss_playback": "JPSS playback",
    "ksat": "KSAT",
    "leaf_space": "Leaf Space",
    "leaf_space_planned": "Leaf Space, with planned stations",
    "nasa": "NASA",
    "poes": "POES",
    "ssc": "SSC",
    "viasat": "Viasat",
}
"""Names of groups of stations, by identifier."""


class CatalogStation(BaseModel):
    """A ground station (or antenna) of a network of the catalog."""

    id: str = Field(..., description="Station identifier.")
    name: str = Field(..., description="Station name.")
    latitude: float = Field(..., description="Latitude (degrees).")
    longitude: float = Field(..., description="Longitude (degrees).")
    elevation: float = Field(
        ..., description="Elevation (meters) of its ground above the WGS 84 ellipsoid."
    )
    bands: list[str] = Field(
        [], description="Bands of its receivers (empty if not cataloged)."
    )
    communications: StationCommunications | None = Field(
        None, description="Its antennas and receivers, if cataloged."
    )


class CatalogStationGroup(BaseModel):
    """
    A group of the stations of a network that serve a use (such as a program)
    or have one operator: a configuration of the catalog.
    """

    id: str = Field(..., description="Group identifier.")
    name: str = Field(..., description="Group name.")
    description: str = Field(..., description="What the group is.")
    stations: list[str] = Field(..., description="Identifiers of its stations.")
    min_elevation_angle: float = Field(
        ...,
        description="Minimum elevation angle (degrees) of contacts with its "
        + "stations: an assumption, not a published mask of a station.",
    )


class CatalogGroundNetwork(BaseModel):
    """A ground station network of the catalog."""

    id: str = Field(..., description="Network identifier.")
    name: str = Field(..., description="Network name.")
    aliases: list[str] = Field([], description="Other names.")
    operator: str = Field(..., description="Organizations that operate it.")
    selection: str = Field(..., description="Why the network is cataloged.")
    as_of: date = Field(..., description="Date of the list of its stations.")
    limitations: list[str] = Field([], description="What it does not represent.")
    default_group: str = Field(..., description="Identifier of its default group.")
    groups: list[CatalogStationGroup] = Field(..., description="Groups of stations.")
    stations: list[CatalogStation] = Field(..., description="Its stations.")


def _get_groups(network: GroundNetwork) -> list[CatalogStationGroup]:
    """
    Gets the groups of stations of a network, without those whose satellites
    use only some contacts (at least a `turnaround` apart), which latency
    analyses do not model.
    """
    return [
        CatalogStationGroup(
            id=key,
            name=GROUP_NAMES.get(key, key.replace("_", " ").capitalize()),
            description=configuration.description,
            stations=list(configuration.members),
            min_elevation_angle=configuration.min_elevation_angle,
        )
        for key, configuration in network.configurations.items()
        if configuration.turnaround is None
    ]


def _get_stations(
    network: GroundNetwork, groups: list[CatalogStationGroup]
) -> list[CatalogStation]:
    """
    Gets the stations of the groups of a network, in the order of its table.
    """
    names = network.get_member_names()
    grouped = {station for group in groups for station in group.stations}
    return [
        CatalogStation(
            id=station.name,
            name=names[station.name],
            latitude=station.latitude,
            longitude=station.longitude,
            elevation=round(station.elevation, 1),
            bands=list(
                dict.fromkeys(
                    receiver.band
                    for receiver in (
                        station.communications.receivers
                        if station.communications
                        else []
                    )
                    if getattr(receiver, "band", None)
                )
            ),
            communications=station.communications,
        )
        for station in network.build(members=[i for i in names if i in grouped])
    ]


@functools.cache
def _list_ground_networks() -> tuple[CatalogGroundNetwork, ...]:
    networks = []
    for network in list_systems():
        if not isinstance(network, GroundNetwork) or network.id in RELAY_NETWORKS:
            continue
        groups = _get_groups(network)
        networks.append(
            CatalogGroundNetwork(
                id=network.id,
                name=network.name,
                aliases=list(network.aliases),
                operator=network.operator,
                selection=network.selection,
                as_of=network.stations.as_of,
                limitations=list(network.limitations),
                default_group=network.default_configuration,
                groups=groups,
                stations=_get_stations(network, groups),
            )
        )
    return tuple(networks)


def list_ground_networks() -> list[CatalogGroundNetwork]:
    """
    Lists the ground station networks of the catalog (loaded once), without
    those that receive data through relay satellites.

    Returns:
        list[CatalogGroundNetwork]: The networks, sorted by identifier.
    """
    return [network.model_copy(deep=True) for network in _list_ground_networks()]


class CatalogRelay(BaseModel):
    """A data relay of the catalog: a system of relay satellites."""

    id: str = Field(..., description="System identifier.")
    name: str = Field(..., description="System name.")
    operator: str = Field(..., description="Organizations that operate it.")
    selection: str = Field(..., description="Why the system is cataloged.")
    relay: Relay = Field(
        ...,
        description="The relay for a latency analysis: its satellites in service "
        + "(neither retired nor in storage), always in contact with the ground, "
        + "and the antennas and receivers of its single access service, if any.",
    )


@functools.cache
def _list_relays() -> tuple[CatalogRelay, ...]:
    return tuple(
        CatalogRelay(
            id=system.id,
            name=system.name,
            operator=system.operator,
            selection=system.selection,
            relay=system.build_relay(
                name=system.id.upper(),
                service=RELAY_SERVICE if RELAY_SERVICE in system.services else None,
            ),
        )
        for system in list_systems()
        if isinstance(system, SatelliteSystem) and system.role == "relaying"
    )


def list_relays() -> list[CatalogRelay]:
    """
    Lists the data relays of the catalog (loaded once).

    Returns:
        list[CatalogRelay]: The relays, sorted by identifier.
    """
    return [relay.model_copy(deep=True) for relay in _list_relays()]
