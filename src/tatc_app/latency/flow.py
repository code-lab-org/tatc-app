"""
Flow of data from satellites to the ground in latency analyses: the data each
satellite generates and stores, and the links it takes, at their rates, through
ground stations and relay satellites with a limited number of antennas (see
`tatc.analysis.compute_data_flow`).

The satellites share antennas, so the flow is that of all of them together, but
it does not depend on the points observed.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from tatc.analysis import DataFlowResult, analyze_data_flow, sample_link_geometry
from tatc.schemas import DataFlow, GroundStation, Relay, Satellite

from ..analysis.schemas import ValuedMember
from ..analysis.summary import (
    DataFlowSummary,
    MemberKind,
    ReceiverDataFlow,
    SatelliteDataFlow,
    VolumeCurve,
)
from ..analysis.timeline import Timeline, build_timeline

# maximum number of samples of the data stored over time
MAX_CURVE_SAMPLES = 200


def can_send_data(
    satellite: Satellite, stations: List[GroundStation], relays: List[Relay]
) -> bool:
    """
    Checks whether a satellite has a transmitter that any ground station or relay
    receives: down to ground stations or across to relays, in a band of its
    receivers (or any band, without receivers).
    """
    transmitters = satellite.communications and satellite.communications.transmitters
    if not transmitters:
        # (the downlink of its resources is in any band)
        return bool(stations)
    return any(
        not endpoint.communications
        or not endpoint.communications.receivers
        or any(r.band == t.band for r in endpoint.communications.receivers)
        for t in transmitters
        for endpoint in (stations if t.link == "downlink" else relays)
    )


@dataclass(frozen=True)
class Flow:
    """
    A data flow to analyze: its satellites, ground stations, and relays, and the
    geometry of their contacts sampled on a grid of time.

    Data are ready to send after a time to process them onboard (`delay`). The
    grid is of the times data are generated: its contacts are that much earlier
    than they are, so that data are ready as they are generated.
    """

    satellites: List[Satellite]
    stations: List[GroundStation]
    relays: List[Relay]
    samples: pd.DataFrame
    start: datetime
    end: datetime
    delay: timedelta
    model: DataFlow

    @classmethod
    def of(  # pylint: disable=too-many-arguments
        cls,
        contacts: pd.DataFrame,
        satellites: List[Satellite],
        stations: List[GroundStation],
        relays: List[Relay],
        start: datetime,
        end: datetime,
        *,
        delay: timedelta,
        model: DataFlow,
    ) -> "Flow":
        """
        Samples the contacts of a data flow.

        Args:
            contacts (pandas.DataFrame): The contacts with ground stations and
                relays.
            satellites (List[tatc.schemas.Satellite]): The satellites.
            stations (List[tatc.schemas.GroundStation]): The ground stations.
            relays (List[tatc.schemas.Relay]): The relays.
            start (datetime.datetime): The start of the analysis period.
            end (datetime.datetime): The end of the analysis period.
            delay (datetime.timedelta): The time to process data onboard.
            model (tatc.schemas.DataFlow): The options of the analysis.

        Returns:
            Flow: The data flow.
        """
        samples = sample_link_geometry(
            contacts, satellites, stations, relays, start=start + delay, step=model.step
        )
        if len(samples):
            samples = samples.assign(time=samples["time"] - delay)
        return cls(
            satellites, stations, relays, samples, start, end - delay, delay, model
        )

    def without(self, member: ValuedMember) -> "Flow":
        """
        Gets the data flow without a member of the design.
        """
        samples = self.samples
        if member.kind == MemberKind.ground_station:
            # (a relay may have a ground station of the same name)
            return replace(
                self,
                stations=[s for s in self.stations if s.name != member.name],
                samples=samples[
                    (samples["ground_station"] != member.name)
                    | samples["relay"].notna()
                ],
            )
        if member.kind == MemberKind.relay:
            return replace(
                self,
                relays=[r for r in self.relays if r.name != member.name],
                samples=samples[samples["relay"] != member.name],
            )
        return replace(
            self,
            satellites=[s for s in self.satellites if s.name not in member.satellites],
            samples=samples[~samples["satellite"].isin(member.satellites)],
        )

    def analyze(self) -> DataFlowResult:
        """
        Analyzes the data flow (with times on its grid: see `delay`).
        """
        return analyze_data_flow(
            pd.DataFrame(),
            self.satellites,
            self.stations,
            self.relays,
            start=self.start,
            end=self.end,
            model=self.model,
            samples=self.samples,
        )

    def find_latencies(
        self,
        result: DataFlowResult,
        observations: gpd.GeoDataFrame,
        processing: timedelta,
    ) -> gpd.GeoDataFrame:
        """
        Finds the latencies of observations: each reaches the ground once the
        data generated up to its end do, unless lost.

        Args:
            result (tatc.analysis.DataFlowResult): The result of the data flow.
            observations (geopandas.GeoDataFrame): The observations.
            processing (datetime.timedelta): The time to process data on the
                ground, which counts toward the latency.

        Returns:
            geopandas.GeoDataFrame: The latencies of the observations of its
                satellites, with the columns of
                :func:`tatc.analysis.compute_latencies`.
        """
        observations = observations[observations["satellite"].isin(result.satellites)]
        found = result.find(observations)
        downlinked = found["downlinked"] + self.delay
        return observations.assign(
            observed=observations["epoch"],
            ground_station=found["ground_station"],
            relay=found["relay"],
            downlinked=downlinked,
            latency=downlinked - observations["epoch"] + processing,
        ).drop(columns=["start", "epoch", "end"])

    def get_links(self, result: DataFlowResult, relayed: bool) -> Timeline:
        """
        Gets the timeline of the links taken to ground stations, or, if
        `relayed`, to relay satellites.
        """
        links = result.schedule
        links = links[links["relay"].notna() == relayed]
        return build_timeline(
            links.assign(
                start=links["start"] + self.delay, end=links["end"] + self.delay
            ),
            self.start,
            (
                [s.name for relay in self.relays for s in relay.satellites]
                if relayed
                else [station.name for station in self.stations]
            ),
            [satellite.name for satellite in self.satellites],
            target_column="relay_satellite" if relayed else "ground_station",
        )

    def summarize(self, result: DataFlowResult) -> DataFlowSummary:
        """
        Summarizes the volumes of data generated, delivered, lost, and stored.
        """
        totals = result.summary[
            ["generated", "delivered", "lost", "final_backlog"]
        ].sum()
        return DataFlowSummary(
            generated=totals["generated"],
            delivered=totals["delivered"],
            lost=totals["lost"],
            stored=totals["final_backlog"],
            curve=self._get_curve(result),
            satellites=[
                SatelliteDataFlow(
                    name=row.satellite,
                    generated=row.generated,
                    delivered=row.delivered,
                    lost=row.lost,
                    stored=row.final_backlog,
                    peak_stored=row.peak_backlog,
                    storage=_optional(row.storage),
                )
                for row in result.summary.itertuples()
            ],
            receivers=[
                ReceiverDataFlow(
                    name=(
                        row.ground_station
                        if pd.isna(row.relay_satellite)
                        else row.relay_satellite
                    ),
                    relay=_optional(row.relay),
                    antennas=_optional(row.antennas),
                    busy=_optional(row.busy_fraction),
                    volume=row.volume,
                )
                for row in result.utilization.itertuples()
            ],
        )

    def _get_curve(self, result: DataFlowResult) -> VolumeCurve:
        """
        Gets the volume stored by all satellites over time.
        """
        stored = result.storage.groupby("time")["backlog"].sum()
        # (evenly sampled, with the last)
        count = min(len(stored), MAX_CURVE_SAMPLES)
        indices = np.unique(np.linspace(0, len(stored) - 1, count).round().astype(int))
        stored = stored.iloc[indices]
        times = (stored.index - pd.Timestamp(self.start)) + self.delay
        return VolumeCurve(
            times=[0.0, *times.total_seconds()],
            volumes=[0.0, *stored.astype(float)],
        )


def _trim(result: DataFlowResult) -> DataFlowResult:
    """
    Trims a result to what finds the latencies of observations and the volume
    delivered, as the storage of every satellite over time takes much more memory.
    """
    return replace(
        result,
        schedule=result.schedule.iloc[:0],
        # (only the times of the grid)
        storage=result.storage[["time"]].drop_duplicates(ignore_index=True),
        utilization=result.utilization.iloc[:0],
    )


@dataclass(frozen=True)
class FlowAnalysis:
    """
    The result of a data flow, and of those without each member of the design,
    kept once analyzed: they do not depend on the points observed, so the chunks
    of points that a worker process analyzes share them.
    """

    flow: Flow
    result: DataFlowResult
    _without: Dict[tuple, DataFlowResult] = field(default_factory=dict)

    def without(self, member: ValuedMember) -> DataFlowResult:
        """
        Gets the result of the data flow without a member of the design (only to
        find latencies and the volume delivered).
        """
        key = (member.kind, member.name, *member.satellites)
        if key not in self._without:
            self._without[key] = _trim(self.flow.without(member).analyze())
        return self._without[key]


def _optional(value):
    """
    Replaces a missing value with `None`.
    """
    return None if pd.isna(value) else value


def get_volume(result: DataFlowResult) -> float:
    """
    Gets the volume (bits) delivered in a data flow.
    """
    return float(result.summary["delivered"].sum())
