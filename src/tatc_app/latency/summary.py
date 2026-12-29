"""
Summaries of latency analysis results over a region: the latency of points, the
contacts of ground stations, the routes of deliveries, and the flow of data.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime
from typing import List, Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from tatc.analysis import summarize_contacts

from ..analysis.metrics import (
    Distribution,
    EventResponseSummary,
    Histogram,
    MemberValueSummary,
    Weighting,
)
from ..analysis.summary import point_weights, seconds, summarize_values, weighted_share


class StationContacts(BaseModel):
    """
    Contacts of satellites with a ground station (or relay) within the
    analysis period.
    """

    name: str = Field(..., description="Ground station (or relay) name.")
    contacts: int = Field(..., description="Number of contacts.")
    duration: float = Field(
        ...,
        description="Total duration (seconds) of contacts, each counted in "
        "full where those of several satellites overlap.",
    )
    mean_duration: Optional[float] = Field(
        None, description="Mean duration (seconds) of contacts, if any."
    )
    longest_gap: float = Field(
        ...,
        description="Longest time (seconds) without a contact, including from "
        "the start and to the end of the period.",
    )
    mean_gap: Optional[float] = Field(
        None,
        description="Mean time (seconds) without a contact between contacts, "
        "if there are any such times.",
    )


class DeliveryRoutes(BaseModel):
    """
    How the data of observations reach the ground, of a latency analysis with
    relays or crosslinks. Data can both cross satellites and be relayed.
    """

    observations: int = Field(..., description="Number of observations.")
    downlinked: int = Field(
        ..., description="Number downlinked within the analysis period."
    )
    relayed: Optional[float] = Field(
        None,
        description="Share of those downlinked through a relay, if there are any "
        "relays.",
    )
    crosslinked: Optional[float] = Field(
        None,
        description="Share of those downlinked by another satellite, with crosslinks.",
    )
    mean_hops: Optional[float] = Field(
        None,
        description="Mean number of crosslinks that carry the data of an "
        "observation downlinked by another satellite, if any.",
    )
    max_hops: Optional[int] = Field(
        None, description="Largest number of crosslinks that carry its data."
    )
    linked_pairs: Optional[int] = Field(
        None,
        description="Number of pairs of satellites with any crosslink, with "
        "crosslinks.",
    )


class VolumeCurve(BaseModel):
    """
    Volume of data over time.
    """

    times: List[float] = Field(
        ..., description="Times (seconds since the start of the analysis)."
    )
    volumes: List[float] = Field(..., description="Volume (bits) at each time.")


class SatelliteDataFlow(BaseModel):
    """
    The data of a satellite over the analysis period, in bits.
    """

    name: str = Field(..., description="Name of the satellite.")
    generated: float = Field(..., description="Data generated.")
    delivered: float = Field(..., description="Data delivered to the ground.")
    lost: float = Field(
        ..., description="Data lost, as generated while the storage was full."
    )
    stored: float = Field(..., description="Data stored at the end.")
    peak_stored: float = Field(..., description="Most data stored at once.")
    storage: Optional[float] = Field(
        None, description="Capacity of the storage, or `null` without a limit."
    )


class ReceiverDataFlow(BaseModel):
    """
    The data that a ground station or relay satellite receives.
    """

    name: str = Field(..., description="Name of the ground station or satellite.")
    relay: Optional[str] = Field(
        None, description="Name of the relay, of a relay satellite."
    )
    antennas: Optional[int] = Field(
        None, description="Number of antennas, or `null` without a limit."
    )
    busy: Optional[float] = Field(
        None,
        description="Share of the antennas' time taken by links, or `null` without "
        "a limit of antennas.",
    )
    volume: float = Field(..., description="Data (bits) received.")


class DataFlowSummary(BaseModel):
    """
    Summary of the flow of data from satellites to the ground, in bits. The data
    generated are those ready to send by the end of the analysis period.
    """

    generated: float = Field(..., description="Data generated.")
    delivered: float = Field(..., description="Data delivered to the ground.")
    lost: float = Field(
        ..., description="Data lost, as generated while a storage was full."
    )
    stored: float = Field(..., description="Data stored onboard at the end.")
    curve: VolumeCurve = Field(
        ..., description="Data stored onboard all satellites over time."
    )
    satellites: List[SatelliteDataFlow] = Field(
        ..., description="Data of each satellite."
    )
    receivers: List[ReceiverDataFlow] = Field(
        ..., description="Data through each ground station and relay satellite."
    )


class LatencySummary(BaseModel):
    """
    Summary of data latency over the points of a region.
    """

    points: int = Field(..., description="Number of points.")
    weighting: Weighting = Field(..., description="Weighting of points.")
    downlinked: float = Field(
        ...,
        description="Weighted share of points with an observation downlinked "
        "within the analysis period.",
    )
    latency: Optional[Distribution] = Field(
        None,
        description="Distribution of the mean latency of points with a "
        "downlinked observation.",
    )
    latency_histogram: Optional[Histogram] = Field(
        None, description="Histogram of the mean latency."
    )
    contacts: int = Field(..., description="Number of contacts with ground stations.")
    contact_duration: Optional[float] = Field(
        None,
        description="Mean duration (seconds) of contacts that end within the "
        "analysis period.",
    )
    stations: Optional[List[StationContacts]] = Field(
        None, description="Contacts with each ground station, in order."
    )
    relays: Optional[List[StationContacts]] = Field(
        None, description="Contacts with each relay, in order, if any."
    )
    routes: Optional[DeliveryRoutes] = Field(
        None,
        description="How data reach the ground, with relays or crosslinks.",
    )
    event_response: Optional[EventResponseSummary] = Field(
        None,
        description="Summary of the response to events, from their onset to "
        "the delivery of an observation, if assessed.",
    )
    data_flow: Optional[DataFlowSummary] = Field(
        None,
        description="Volumes of data generated, delivered, lost, and stored, if "
        "requested.",
    )
    member_value: Optional[MemberValueSummary] = Field(
        None, description="Value of each member of the design, if measured."
    )


def summarize_latency(
    points: pd.DataFrame,
    contacts: pd.DataFrame,
    weighting: Weighting,
) -> LatencySummary:
    """
    Summarizes latency statistics of points.

    Args:
        points (pandas.DataFrame): The reduced statistics of points (mean
            `latency`, and point `geometry`).
        contacts (pandas.DataFrame): The contacts (`start` and `end`).
        weighting (Weighting): The weighting of points.

    Returns:
        LatencySummary: The summary.
    """
    weights = point_weights(points, weighting)
    values = seconds(points["latency"])
    latency, latency_histogram = summarize_values(values, weights)
    contact_duration = None
    count = 0
    if contacts is not None and not contacts.empty:
        count = len(contacts)
        durations = (
            pd.to_datetime(contacts["end"], utc=True)
            - pd.to_datetime(contacts["start"], utc=True)
        ).dt.total_seconds()
        if durations.notna().any():
            contact_duration = float(durations.mean())
    return LatencySummary(
        points=len(points),
        weighting=weighting,
        downlinked=weighted_share(np.isfinite(values), weights),
        latency=latency,
        latency_histogram=latency_histogram,
        contacts=count,
        contact_duration=contact_duration,
    )


def summarize_stations(
    contacts: pd.DataFrame,
    stations: List[str],
    start: datetime,
    end: datetime,
    by: str = "ground_station",
) -> List[StationContacts]:
    """
    Summarizes the contacts of satellites with each ground station (or relay).

    Args:
        contacts (pandas.DataFrame): The contacts (`ground_station`, `start`,
            and `end`).
        stations (List[str]): The names of the ground stations.
        start (datetime.datetime): The start of the analysis period.
        end (datetime.datetime): The end of the analysis period.
        by (str): The column of the names (`relay` for relays).

    Returns:
        List[StationContacts]: The contacts of each station (in order),
            including those without any.
    """
    rows = {}
    if contacts is not None and not contacts.empty:
        rows = summarize_contacts(contacts, start, end, by).to_dict(orient="index")
    result = []
    for name in stations:
        row = rows.get(name)
        if row is None:
            result.append(
                StationContacts(
                    name=name,
                    contacts=0,
                    duration=0,
                    longest_gap=(end - start).total_seconds(),
                )
            )
            continue
        result.append(
            StationContacts(
                name=name,
                contacts=row["contacts"],
                duration=60 * row["minutes"],
                mean_duration=60 * row["mean_minutes"],
                longest_gap=row["longest_gap"].total_seconds(),
                mean_gap=(
                    None
                    if pd.isna(row["mean_gap"])
                    else row["mean_gap"].total_seconds()
                ),
            )
        )
    return result
