from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
import pandas as pd
from tatc.analysis import (
    collect_downlinks,
    collect_observations,
    collect_relay_contacts,
    compute_data_flow,
    reduce_latencies,
)
from tatc.generation import generate_points_uniform_spacing
from tatc.schemas import (
    CircularOrbit,
    Crosslinks,
    DataFlow,
    DataGeneration,
    GeosynchronousOrbit,
    GroundStation,
    Instrument,
    Receiver,
    Relay,
    RelayCommunications,
    Satellite,
    SpacecraftCommunications,
    SpacecraftResources,
    StationCommunications,
    Transmitter,
    WalkerConstellation,
)

from tatc_app import limits
from tatc_app.analysis import endpoints
from tatc_app.analysis.schemas import EventResponseOptions, MemberValueOptions
from tatc_app.generation.schemas import CellGenerator, PointGenerator
from tatc_app.latency import tasks
from tatc_app.latency.flow import Flow
from tatc_app.latency.schemas import (
    DataFlowOptions,
    LatencyAnalysisRequest,
    LatencyAnalysisResult,
)
from tatc_app.utils.serialization import from_geojson

from .base import TatcTestCase

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = START + timedelta(hours=12)
MINUTE = timedelta(minutes=1)
ANALYZE = Flow.analyze


class DataFlowTestCase(TatcTestCase):
    """
    Latency analyses through the flow of data.
    """

    def setUp(self):
        super().setUp()
        self.constellation = WalkerConstellation(
            name="W",
            orbit=CircularOrbit(mean_altitude=800e3, inclination=80, epoch=START),
            instruments=[Instrument(name="I", field_of_regard=110.0)],
            number_satellites=6,
            number_planes=2,
            resources=SpacecraftResources(storage=100e9),
            communications=SpacecraftCommunications(
                generation=DataGeneration(rate=20e6),
                transmitters=[
                    Transmitter(band="X", max_data_rate=150e6),
                    Transmitter(band="Ka", link="crosslink", max_data_rate=50e6),
                ],
            ),
        )
        self.stations = [
            GroundStation(
                name=name,
                latitude=latitude,
                longitude=longitude,
                communications=StationCommunications(antennas=1),
            )
            for name, latitude, longitude in (
                ("Svalbard", 78.23, 15.4),
                ("Wallops", 37.9, -75.5),
            )
        ]
        self.relay = Relay(
            name="GEO",
            satellites=[
                Satellite(
                    name=f"GEO {longitude}",
                    orbit=GeosynchronousOrbit(longitude=longitude, epoch=START),
                )
                for longitude in (-120, 60)
            ],
            communications=RelayCommunications(antennas=1),
        )
        self.points = generate_points_uniform_spacing(4000e3)

    def request(self, **options) -> LatencyAnalysisRequest:
        return LatencyAnalysisRequest(
            **{
                "satellites": [self.constellation],
                "stations": self.stations,
                "start": START,
                "end": END,
                "points": PointGenerator(method="equally_spaced", distance=4000e3),
                "cells": CellGenerator(method="equally_spaced", distance=8000e3),
                "data_flow": DataFlowOptions(),
                **options,
            }
        )

    def run_latency(self, **options) -> LatencyAnalysisResult:
        # in several tasks, each of a chunk of points
        with mock.patch.object(endpoints, "CHUNK_SIZE", 20):
            return self.analysis_result(
                "/analyze/latency", self.request(**options), LatencyAnalysisResult
            )

    def collect(self, relays=()):
        """Collects the observations and contacts of the constellation."""
        members = self.constellation.generate_members()
        contacts = collect_downlinks(self.stations, members, START, END).assign(
            relay=None, relay_satellite=None
        )
        if relays:
            contacts = pd.concat(
                [contacts, collect_relay_contacts(relays, members, START, END)],
                ignore_index=True,
            )
        return (
            collect_observations(
                self.points, members, START, END, instrument_index=None
            ),
            contacts,
            members,
        )

    def merge_latencies(self, result: LatencyAnalysisResult, latencies):
        """Merges the points of results with the expected latencies."""
        actual = from_geojson(result.points.model_dump_json(), timedeltas=["latency"])
        merged = actual.merge(
            reduce_latencies(latencies, targets=self.points),
            on="target_hash",
            suffixes=("", "_expected"),
        )
        self.assertEqual(len(merged), len(self.points))
        self.assertTrue((merged["samples"] == merged["samples_expected"]).all())
        self.assertGreater(merged["latency"].notna().sum(), 0)
        return merged

    def assert_data_flow(self, result, model, relays=()) -> None:
        """
        Checks the results against a data flow computed at once by TAT-C.
        """
        observations, contacts, members = self.collect(relays)
        latencies, flow = compute_data_flow(
            observations,
            contacts,
            members,
            self.stations,
            relays,
            start=START,
            end=END,
            model=model,
        )
        merged = self.merge_latencies(result, latencies)
        np.testing.assert_allclose(
            merged["latency"].dt.total_seconds(),
            merged["latency_expected"].dt.total_seconds(),
            atol=0.01,
        )
        summary = result.summary.data_flow
        for name, expected in (
            ("generated", "generated"),
            ("delivered", "delivered"),
            ("lost", "lost"),
            ("stored", "final_backlog"),
            ("peak_stored", "peak_backlog"),
        ):
            np.testing.assert_allclose(
                [getattr(satellite, name) for satellite in summary.satellites],
                flow.summary[expected],
                err_msg=name,
            )
            if name != "peak_stored":
                np.testing.assert_allclose(
                    getattr(summary, name), flow.summary[expected].sum(), err_msg=name
                )
        np.testing.assert_allclose(
            [receiver.volume for receiver in summary.receivers],
            flow.utilization["volume"],
        )
        np.testing.assert_allclose(
            [receiver.busy for receiver in summary.receivers],
            flow.utilization["busy_fraction"],
        )
        links = len(result.links.start)
        if relays:
            links += len(result.relay_links.start)
        self.assertEqual(links, len(flow.schedule))

    def test_data_flow(self):
        for during_contact, streaming in (("end", False), ("immediate", True)):
            with self.subTest(during_contact=during_contact):
                result = self.run_latency(during_contact=during_contact)
                self.assert_data_flow(result, DataFlow(streaming=streaming))
        flow = result.summary.data_flow
        # storage overflows, and data are generated, delivered, lost, or stored
        self.assertGreater(flow.lost, 0)
        self.assertAlmostEqual(
            flow.generated / (flow.delivered + flow.lost + flow.stored), 1
        )
        self.assertEqual({s.storage for s in flow.satellites}, {100e9})
        self.assertEqual([r.name for r in flow.receivers], ["Svalbard", "Wallops"])
        self.assertEqual([r.antennas for r in flow.receivers], [1, 1])
        # the data stored over time
        self.assertEqual(flow.curve.times[0], 0)
        self.assertEqual(flow.curve.times[-1], 12 * 3600)
        self.assertLessEqual(len(flow.curve.times), 201)
        self.assertAlmostEqual(flow.curve.volumes[-1] / flow.stored, 1)
        # one antenna links with one satellite at a time, unlike contacts
        self.assertIsNone(result.relay_links)
        for station in range(2):
            links = sorted(
                (start, end)
                for target, start, end in zip(
                    result.links.target, result.links.start, result.links.end
                )
                if target == station
            )
            for (_, end), (start, _) in zip(links, links[1:]):
                self.assertLessEqual(end, start)
        # and the map shows links rather than contacts
        czml = self.get_json(f"/analyze/latency/{self.task_id}/czml")
        self.assertTrue(any(p["id"].startswith("link/gs/") for p in czml))

    def test_step(self):
        result = self.run_latency(data_flow=DataFlowOptions(step=2 * MINUTE))
        self.assert_data_flow(result, DataFlow(streaming=False, step=2 * MINUTE))

    def test_relays(self):
        result = self.run_latency(relays=[self.relay])
        self.assert_data_flow(result, DataFlow(streaming=False), [self.relay])
        receivers = result.summary.data_flow.receivers
        self.assertEqual(
            [(r.name, r.relay) for r in receivers],
            [
                ("Svalbard", None),
                ("Wallops", None),
                ("GEO -120", "GEO"),
                ("GEO 60", "GEO"),
            ],
        )
        self.assertGreater(receivers[-1].volume, 0)
        self.assertGreater(result.summary.routes.relayed, 0)

    def test_ample_rates(self):
        # with ample rates and antennas, data arrive as soon as they are ready
        # during a contact, or else at the start of the next, within a time step
        self.constellation.communications.transmitters[0].max_data_rate = 1e12
        self.constellation.resources = None
        for station in self.stations:
            station.communications = None
        observations, contacts, members = self.collect()
        periods = {
            name: sorted(zip(group["start"], group["end"]))
            for name, group in contacts.groupby("satellite")
        }
        step = timedelta(seconds=30)

        def deliver(ready, tolerance):
            """Finds deliveries, with contacts longer by a tolerance."""
            return pd.Series(
                [
                    min(
                        (
                            max(time, start - tolerance)
                            for start, end in periods[name]
                            if time < end + tolerance
                        ),
                        default=END + step,
                    )
                    for name, time in zip(observations["satellite"], ready)
                ],
                index=observations.index,
            )

        for onboard in (0 * MINUTE, 7 * MINUTE, 45.4 * MINUTE):
            with self.subTest(onboard=onboard):
                flow = Flow.of(
                    contacts,
                    members,
                    self.stations,
                    [],
                    START,
                    END,
                    delay=onboard,
                    model=DataFlow(streaming=True),
                )
                latencies = flow.find_latencies(
                    flow.analyze(), observations, 10 * MINUTE
                )
                downlinked = latencies["downlinked"].fillna(END + step)
                ready = observations["end"] + onboard
                # (times are rounded to nanoseconds)
                earliest = deliver(ready, step) - timedelta(microseconds=1)
                self.assertTrue((downlinked >= earliest).all())
                self.assertTrue((downlinked <= deliver(ready, 0 * step) + step).all())
                self.assertGreater(latencies["downlinked"].notna().mean(), 0.8)
                # processing on the ground counts toward the latency
                delivered = latencies.dropna(subset="latency")
                self.assertTrue(
                    (
                        delivered["latency"]
                        == delivered["downlinked"] - delivered["observed"] + 10 * MINUTE
                    ).all()
                )
                # as in the results of an analysis
                result = self.run_latency(
                    during_contact="immediate",
                    onboard_processing=onboard,
                    processing=10 * MINUTE,
                )
                summary = result.summary.data_flow
                self.assertEqual(summary.lost, 0)
                self.assertEqual({r.busy for r in summary.receivers}, {None})
                self.assertAlmostEqual(
                    summary.generated / (6 * 20e6 * (12 * 3600 - onboard.seconds)), 1
                )
                merged = self.merge_latencies(result, latencies)
                np.testing.assert_allclose(
                    merged["latency"].dt.total_seconds(),
                    merged["latency_expected"].dt.total_seconds(),
                    atol=0.01,
                )

    def test_event_response(self):
        options = {"event_response": EventResponseOptions(deadline=3 * 60 * MINUTE)}
        timed = self.run_latency(data_flow=None, **options)
        self.assertIsNone(timed.summary.data_flow)
        self.assertIsNone(timed.links)
        flow = self.run_latency(**options)
        # contention and lost data delay the response
        self.assertLess(
            flow.summary.event_response.within_deadline,
            timed.summary.event_response.within_deadline,
        )

    def test_member_flows_of_chunks(self):
        # the flow without each member is analyzed once for all chunks of points
        tasks._analyze_flow_cached.cache_clear()
        options = {
            "member_value": MemberValueOptions(satellites="systems"),
            "onboard_processing": 7 * MINUTE,
        }
        with mock.patch.object(Flow, "analyze", autospec=True) as analyze:
            analyze.side_effect = ANALYZE
            result = self.run_latency(**options)
        # (in several chunks of 20)
        self.assertGreater(result.summary.points, 20)
        self.assertEqual(analyze.call_count, 2 + len(self.stations))

    def test_resources(self):
        # the rates of a satellite's resources and instruments
        satellite = Satellite(
            name="S",
            orbit=self.constellation.orbit,
            instruments=[{"name": "I", "resources": {"data_rate": 5e6}}],
            resources=SpacecraftResources(downlink_rate=100e6),
        )
        (flow,) = self.run_latency(satellites=[satellite]).summary.data_flow.satellites
        self.assertAlmostEqual(flow.generated, 5e6 * 12 * 3600)
        self.assertEqual(flow.lost, 0)
        self.assertIsNone(flow.storage)

    def test_invalid_requests(self):
        satellite = Satellite(name="S", orbit=self.constellation.orbit)
        downlink = self.constellation.communications.model_copy(
            update={"transmitters": [Transmitter(band="X", max_data_rate=1e6)]}
        )
        ka_band = StationCommunications(receivers=[Receiver(band="Ka")])
        for options, message in (
            ({"crosslinks": Crosslinks()}, "crosslinks"),
            ({"during_contact": "next"}, "next contact"),
            ({"onboard_processing": END - START}, "Onboard processing"),
            (
                {"satellites": [self.constellation, satellite]},
                "downlink rate to analyze data volumes: S.",
            ),
            (
                {
                    "satellites": [
                        satellite.model_copy(update={"communications": downlink})
                    ],
                    "stations": [],
                    "relays": [self.relay],
                },
                "receives the transmitters (or bands) of satellites: S.",
            ),
            (
                {
                    "stations": [
                        self.stations[0].model_copy(update={"communications": ka_band})
                    ]
                },
                "W 1, W 2, W 3, W 4, W 5, and 1 more",
            ),
        ):
            with self.subTest(message=message):
                with self.assertRaises(ValueError) as error:
                    self.request(**options)
                self.assertIn(message, str(error.exception))
        # (they are valid without a data flow)
        self.request(satellites=[satellite], during_contact="next", data_flow=None)
        # 6 satellites for 1440 steps
        valid = self.request().model_dump_json(by_alias=True)
        self.assertEqual(limits.MAX_FLOW_SAMPLES, 3_000_000)
        with mock.patch.object(limits, "MAX_FLOW_SAMPLES", 8639):
            response = self.client.post(
                "/analyze/latency",
                content=valid,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(response.status_code, 422)
            self.assertIn("Too many time steps", response.text)
            self.request(data_flow=DataFlowOptions(step=31))
        # and in the data flows without the constellation and each station
        count = 8640 * (2 + len(self.stations))
        options = {"member_value": MemberValueOptions(satellites="systems")}
        with mock.patch.object(limits, "MAX_FLOW_SAMPLES", count):
            self.request(**options)
        with mock.patch.object(limits, "MAX_FLOW_SAMPLES", count - 1):
            with self.assertRaisesRegex(ValueError, "data flows"):
                self.request(**options)
