"""
Networks of surface stations and weather radars of the TAT-C system catalog
(`tatc.catalog`), whose measurements satellites match in matchup analyses.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from __future__ import annotations

import functools
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from tatc.catalog import RadarNetwork, SurfaceNetwork, list_systems


class CatalogSurfaceNetwork(BaseModel):
    """A network of surface stations or weather radars of the catalog."""

    id: str = Field(..., description="Network identifier.")
    name: str = Field(..., description="Network name.")
    aliases: list[str] = Field([], description="Other names.")
    kind: Literal["site", "radar"] = Field(
        ..., description="Whether it is of surface stations or weather radars."
    )
    operator: str = Field(..., description="Organizations that operate it.")
    selection: str = Field(..., description="What the network is.")
    as_of: date = Field(..., description="Date of the list of its stations.")
    stations: int = Field(..., description="Number of its stations.")


@functools.cache
def _list_surface_networks() -> tuple[CatalogSurfaceNetwork, ...]:
    return tuple(
        CatalogSurfaceNetwork(
            id=network.id,
            name=network.name,
            aliases=list(network.aliases),
            kind="radar" if isinstance(network, RadarNetwork) else "site",
            operator=network.operator,
            selection=network.selection,
            as_of=network.stations.as_of,
            stations=len(network.get_member_names()),
        )
        for network in list_systems()
        if isinstance(network, (SurfaceNetwork, RadarNetwork))
    )


def list_surface_networks() -> list[CatalogSurfaceNetwork]:
    """
    Lists the networks of surface stations and weather radars of the catalog
    (loaded once).

    Returns:
        list[CatalogSurfaceNetwork]: The networks, sorted by identifier.
    """
    return [network.model_copy() for network in _list_surface_networks()]
