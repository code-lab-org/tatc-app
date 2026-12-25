from datetime import datetime, timedelta, timezone
from unittest import mock

import pandas as pd
from tatc.analysis import (
    collect_crosslinks,
    collect_downlinks,
    collect_observations,
    collect_relay_contacts,
    compute_latencies,
    reduce_latencies,
)
from tatc.generation import generate_points_uniform_spacing
from tatc.schemas import (
    CircularOrbit,
    Crosslinks,
    GeneralPerturbationsOrbit,
    GeosynchronousOrbit,
    GroundStation,
    Instrument,
    Point,
    Relay,
    Satellite,
    WalkerConstellation,
)

from tatc_app import limits
from tatc_app.analysis import endpoints
from tatc_app.analysis.schemas import EventResponseOptions
from tatc_app.generation.schemas import CellGenerator, PointGenerator
from tatc_app.latency import router as latency_router
from tatc_app.latency.schemas import LatencyAnalysisRequest, LatencyAnalysisResult
from tatc_app.utils.serialization import from_geojson

from .base import TLE, TatcTestCase


class LatencyAnalysisTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.satellite = WalkerConstellation(
            name="Test",
            orbit=GeneralPerturbationsOrbit.from_tle(TLE),
            instruments=[Instrument(name="Test", field_of_regard=180.0)],
            number_satellites=4,
            number_planes=2,
        )
        self.stations = [
            GroundStation(name="Svalbard", latitude=78.23, longitude=15.39),
            GroundStation(name="Wallops", latitude=37.94, longitude=-75.46),
        ]
        self.start = datetime(2022, 6, 1, tzinfo=timezone.utc)
        self.end = datetime(2022, 6, 2, tzinfo=timezone.utc)

    def test_analyze_latency(self):
        result = self.analysis_result(
            "/analyze/latency",
            LatencyAnalysisRequest(
                satellites=[self.satellite],
                stations=self.stations,
                start=self.start,
                end=self.end,
                points=PointGenerator(method="equally_spaced", distance=5000e3),
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
            ),
            LatencyAnalysisResult,
        )
        points = generate_points_uniform_spacing(5000e3)
        members = self.satellite.generate_members()
        expected = reduce_latencies(
            compute_latencies(
                collect_observations(
                    points, members, self.start, self.end, instrument_index=None
                ),
                collect_downlinks(self.stations, members, self.start, self.end),
            ),
            targets=points,
        )
        actual = from_geojson(result.points.model_dump_json(), timedeltas=["latency"])
        self.assertEqual(len(actual), len(points))
        merged = actual.merge(expected, on="target_hash", suffixes=("", "_expected"))
        self.assertEqual(len(merged), len(points))
        self.assertTrue((merged["samples"] == merged["samples_expected"]).all())
        self.assertTrue(
            (
                (merged["latency"] - merged["latency_expected"])
                .abs()
                .fillna(pd.Timedelta(0))
                < timedelta(seconds=1)
            ).all()
        )
        # timelines of observations (to downlink) and contacts
        self.assertEqual(len(result.timeline.start), int(expected["samples"].sum()))
        self.assertEqual(result.contacts.targets, ["Svalbard", "Wallops"])
        self.assertGreater(len(result.contacts.start), 0)
        self.assertTrue(
            all(e > s for s, e in zip(result.contacts.start, result.contacts.end))
        )
        # czml document with stations and contact links
        czml = self.get_json(f"/analyze/latency/{self.task_id}/czml")
        ids = [packet["id"] for packet in czml]
        self.assertIn("gs/Svalbard", ids)
        self.assertTrue(any(i.startswith("link/gs/") for i in ids))
        link = next(p for p in czml if p["id"].startswith("link/gs/"))
        self.assertTrue(
            link["polyline"]["positions"]["references"][1].startswith("sat/")
        )

    def test_analyze_latency_event_response(self):
        result = self.analysis_result(
            "/analyze/latency",
            LatencyAnalysisRequest(
                satellites=[self.satellite],
                stations=self.stations,
                start=self.start,
                end=self.end,
                points=PointGenerator(method="equally_spaced", distance=5000e3),
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
                event_response=EventResponseOptions(deadline=timedelta(hours=6)),
            ),
            LatencyAnalysisResult,
        )
        for feature in result.points.features:
            p = feature.properties
            # answered by observations that are downlinked, some time after
            # the latency of any one of them
            self.assertEqual(p["latency"] is not None, p["responded"] > 0)
            self.assertLessEqual(p["within_deadline"], p["responded"] + 1e-9)
            if p["response"] is not None:
                self.assertLessEqual(p["response"], p["max_response"])
        self.assertIn("within_deadline", result.cells.features[0].properties)
        summary = result.summary.event_response
        self.assertEqual(summary.deadline, 6 * 3600)
        self.assertGreater(summary.within_deadline, 0)
        self.assertLessEqual(summary.responded, result.summary.downlinked)

    def test_analyze_latency_event_response_unobserved(self):
        # no observation of the point (nor any downlink of one)
        result = self.analysis_result(
            "/analyze/latency",
            LatencyAnalysisRequest(
                satellites=[
                    self.satellite.model_copy(
                        update={
                            "instruments": [
                                Instrument(name="Test", field_of_regard=1.0)
                            ]
                        }
                    )
                ],
                stations=self.stations,
                start=self.start,
                end=self.start + timedelta(minutes=10),
                points=[Point(id=0, latitude=-89, longitude=0)],
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
                event_response=EventResponseOptions(),
            ),
            LatencyAnalysisResult,
        )
        self.assertEqual(result.points.features[0].properties["responded"], 0)
        self.assertEqual(result.summary.event_response.responded, 0)
        self.assertIsNone(result.summary.event_response.response)

    def test_duplicate_station_names(self):
        response = self.client.post(
            "/analyze/latency",
            json={
                "satellites": [self.satellite.model_dump(mode="json")],
                "stations": [s.model_dump(mode="json") for s in self.stations[:1]] * 2,
                "start": "2022-06-01T00:00:00Z",
                "end": "2022-06-02T00:00:00Z",
                "points": {"method": "equally_spaced", "distance": 5000e3},
                "cells": {"method": "equally_spaced", "distance": 5000e3},
            },
        )
        self.assertEqual(response.status_code, 422)


class LinkedLatencyTestCase(TatcTestCase):
    """
    Latency analyses with relays, crosslinks, and processing times.
    """

    def setUp(self):
        super().setUp()
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.end = self.start + timedelta(hours=12)
        self.constellation = WalkerConstellation(
            name="Test",
            orbit=CircularOrbit(mean_altitude=1200e3, inclination=60, epoch=self.start),
            instruments=[Instrument(name="Test", field_of_regard=120.0)],
            number_satellites=8,
            number_planes=1,
        )
        self.members = self.constellation.generate_members()
        self.stations = [GroundStation(name="Svalbard", latitude=78.23, longitude=15.4)]
        self.relays = [
            Relay(
                name="GEO",
                satellites=[
                    Satellite(
                        name=f"GEO {longitude}",
                        orbit=GeosynchronousOrbit(
                            longitude=longitude, epoch=self.start
                        ),
                    )
                    for longitude in (-120, 60)
                ],
            )
        ]
        self.points = generate_points_uniform_spacing(4000e3)

    def request(self, **options) -> LatencyAnalysisRequest:
        return LatencyAnalysisRequest(
            **{
                "satellites": [self.constellation],
                "stations": self.stations,
                "start": self.start,
                "end": self.end,
                "points": PointGenerator(method="equally_spaced", distance=4000e3),
                "cells": CellGenerator(method="equally_spaced", distance=4000e3),
                **options,
            }
        )

    def run_latency(self, **options) -> LatencyAnalysisResult:
        return self.analysis_result(
            "/analyze/latency", self.request(**options), LatencyAnalysisResult
        )

    def observations(self, members=None):
        return collect_observations(
            self.points,
            members or self.members,
            self.start,
            self.end,
            instrument_index=None,
        )

    def downlinks(self, members=None):
        return collect_downlinks(
            self.stations, members or self.members, self.start, self.end
        )

    def assert_latencies(self, result: LatencyAnalysisResult, latencies) -> None:
        """
        Checks the results against latencies computed at once by TAT-C.
        """
        expected = reduce_latencies(latencies, targets=self.points)
        actual = from_geojson(result.points.model_dump_json(), timedeltas=["latency"])
        merged = actual.merge(expected, on="target_hash", suffixes=("", "_expected"))
        self.assertEqual(len(merged), len(self.points))
        self.assertTrue((merged["samples"] == merged["samples_expected"]).all())
        self.assertTrue(
            (merged["latency"].isna() == merged["latency_expected"].isna()).all()
        )
        difference = (merged["latency"] - merged["latency_expected"]).abs()
        self.assertLess(difference.max(), timedelta(seconds=1))
        self.assertGreater(merged["latency"].notna().sum(), 0)

    def czml_ids(self) -> list[str]:
        czml = self.get_json(f"/analyze/latency/{self.task_id}/czml")
        return [packet["id"] for packet in czml]

    def test_crosslinks(self):
        crosslinks = Crosslinks(
            links="intra-plane",
            min_grazing_altitude=100e3,
            crosslink_time=timedelta(seconds=30),
            buffer_time=timedelta(seconds=10),
        )
        # (in several tasks, each routing the data of a chunk of points)
        with mock.patch.object(endpoints, "CHUNK_SIZE", 20):
            result = self.run_latency(
                crosslinks=crosslinks,
                event_response=EventResponseOptions(deadline=timedelta(hours=1)),
            )
        links = collect_crosslinks(
            self.members,
            self.start,
            self.end,
            links="intra-plane",
            min_grazing_altitude=100e3,
        )
        self.assertGreater(len(links), 0)
        latencies = compute_latencies(
            self.observations(),
            self.downlinks(),
            crosslinks=links,
            crosslink_time=timedelta(seconds=30),
            buffer_time=timedelta(seconds=10),
        )
        self.assert_latencies(result, latencies)
        # the contacts and crosslinks are given once
        self.assertEqual(len(result.contacts.start), len(self.downlinks()))
        self.assertEqual(len(result.crosslinks.start), len(links))
        self.assertIsNone(result.relay_contacts)
        routes = result.summary.routes
        downlinked = latencies[latencies["downlinked"].notna()]
        crossed = downlinked[downlinked["hops"] > 0]
        self.assertEqual(routes.observations, len(latencies))
        self.assertEqual(routes.downlinked, len(downlinked))
        self.assertAlmostEqual(routes.crosslinked, len(crossed) / len(downlinked))
        self.assertAlmostEqual(routes.mean_hops, crossed["hops"].mean())
        self.assertEqual(routes.max_hops, crossed["hops"].max())
        self.assertEqual(routes.linked_pairs, 8)
        self.assertIsNone(routes.relayed)
        ids = self.czml_ids()
        self.assertTrue(any(i.startswith("link/sat/") for i in ids))
        with mock.patch.object(latency_router, "MAX_DRAWN_PAIRS", 7):
            ids = self.czml_ids()
        self.assertFalse(any(i.startswith("link/sat/") for i in ids))
        # data arrive sooner than without crosslinks
        direct = self.run_latency()
        self.assertIsNone(direct.summary.routes)
        self.assertIsNone(direct.crosslinks)
        self.assertLess(result.summary.latency.mean, direct.summary.latency.mean)

    def test_crosslinks_of_pairs(self):
        names = [member.name for member in self.members]
        pairs = [(names[0], names[1]), (names[2], names[1]), (names[3], names[4])]
        # (without the pair of an excluded satellite)
        result = self.run_latency(
            crosslinks=Crosslinks(pairs=pairs), exclude_members=[names[3]]
        )
        found = {
            frozenset((result.crosslinks.targets[t], result.crosslinks.members[m]))
            for t, m in zip(result.crosslinks.target, result.crosslinks.member)
        }
        self.assertEqual(found, {frozenset(pair) for pair in pairs[:2]})
        self.assertEqual(result.summary.routes.linked_pairs, 2)

    def test_crosslinks_of_no_pairs(self):
        # of one satellite, or of pairs that are all excluded
        names = [member.name for member in self.members]
        for options in (
            {
                "satellites": [self.members[0]],
                "crosslinks": Crosslinks(),
            },
            {
                "crosslinks": Crosslinks(pairs=[(names[0], names[1])]),
                "exclude_members": names[1:],
            },
        ):
            result = self.run_latency(**options)
            self.assertEqual(result.crosslinks.start, [])
            routes = result.summary.routes
            self.assertEqual(routes.linked_pairs, 0)
            self.assertEqual(routes.crosslinked, 0)
            self.assertIsNone(routes.max_hops)

    def test_relays(self):
        result = self.run_latency(relays=self.relays, during_contact="immediate")
        relay_contacts = collect_relay_contacts(
            self.relays, self.members, self.start, self.end
        )
        downlinks = pd.concat(
            [self.downlinks().assign(relay=None, relay_satellite=None), relay_contacts],
            ignore_index=True,
        )
        latencies = compute_latencies(self.observations(), downlinks, "immediate")
        self.assert_latencies(result, latencies)
        # the contacts of stations and relays are apart
        self.assertEqual(len(result.contacts.start), len(self.downlinks()))
        self.assertEqual(result.summary.contacts, len(self.downlinks()))
        self.assertEqual(result.relay_contacts.targets, ["GEO -120", "GEO 60"])
        self.assertEqual(len(result.relay_contacts.start), len(relay_contacts))
        (relay,) = result.summary.relays
        self.assertEqual((relay.name, relay.contacts), ("GEO", len(relay_contacts)))
        routes = result.summary.routes
        downlinked = latencies[latencies["downlinked"].notna()]
        self.assertAlmostEqual(
            routes.relayed, downlinked["relay"].notna().sum() / len(downlinked)
        )
        self.assertGreater(routes.relayed, 0.5)
        self.assertIsNone(routes.crosslinked)
        # the relay satellites are drawn, without footprints, apart from members
        ids = self.czml_ids()
        self.assertIn("relay/GEO 60", ids)
        self.assertNotIn("sat/GEO 60", ids)
        self.assertTrue(any(i.startswith("link/relay/GEO 60/") for i in ids))
        self.assertEqual(
            [track.name for track in result.relay_tracks.tracks], ["GEO -120", "GEO 60"]
        )
        self.assertEqual(len(result.tracks.tracks), len(self.members))

    def test_relays_without_stations(self):
        result = self.run_latency(stations=[], relays=self.relays)
        self.assertEqual(result.stations, [])
        self.assertEqual(result.contacts.start, [])
        self.assertEqual(result.summary.stations, [])
        self.assertEqual(result.summary.contacts, 0)
        self.assertEqual(result.summary.routes.relayed, 1)

    def test_relay_with_ground_station(self):
        # a relay satellite below the horizon of its station relays nothing
        relay = self.relays[0].model_copy(
            update={
                "ground_stations": [
                    GroundStation(name="Dongara", latitude=-29.05, longitude=115.3)
                ]
            }
        )
        result = self.run_latency(relays=[relay])
        contacts = result.relay_contacts
        self.assertEqual({contacts.targets[t] for t in contacts.target}, {"GEO 60"})
        # (nor is its station a station of the analysis)
        self.assertEqual([s.name for s in result.summary.stations], ["Svalbard"])

    def test_relays_and_crosslinks(self):
        relay = self.relays[0].model_copy(
            update={"satellites": self.relays[0].satellites[:1]}
        )
        result = self.run_latency(
            relays=[relay], crosslinks=Crosslinks(), during_contact="immediate"
        )
        latencies = compute_latencies(
            self.observations(),
            pd.concat(
                [
                    self.downlinks().assign(relay=None, relay_satellite=None),
                    collect_relay_contacts(relay, self.members, self.start, self.end),
                ],
                ignore_index=True,
            ),
            "immediate",
            crosslinks=collect_crosslinks(self.members, self.start, self.end),
        )
        self.assert_latencies(result, latencies)
        self.assertGreater(result.summary.routes.relayed, 0)
        self.assertGreater(result.summary.routes.crosslinked, 0)

    def test_processing(self):
        minutes = timedelta(minutes=1)
        event_response = EventResponseOptions(deadline=timedelta(hours=3))
        result = self.run_latency(
            onboard_processing=5 * minutes,
            processing=20 * minutes,
            event_response=event_response,
        )
        latencies = compute_latencies(
            self.observations(),
            self.downlinks(),
            onboard_processing=5 * minutes,
            processing=20 * minutes,
        )
        self.assert_latencies(result, latencies)
        # processing on the ground delays each delivery of the same downlinks
        onboard = self.run_latency(
            onboard_processing=5 * minutes, event_response=event_response
        )
        self.assertAlmostEqual(
            result.summary.latency.mean - onboard.summary.latency.mean, 1200, 1
        )
        self.assertEqual(result.timeline.end, onboard.timeline.end)
        self.assertGreater(
            result.summary.event_response.response.mean,
            onboard.summary.event_response.response.mean + 600,
        )

    def test_invalid_links(self):
        request = self.request(relays=self.relays, crosslinks=Crosslinks())
        valid = request.model_dump(mode="json", by_alias=False)
        relay = valid["relays"][0]
        for change, message in (
            ({"stations": [], "relays": []}, "At least one ground station or relay"),
            ({"relays": [relay, relay]}, "Relay names must be unique"),
            (
                {"relays": [relay, {**relay, "name": "Other"}]},
                "names of relay satellites must be unique",
            ),
            ({"crosslinks": {"pairs": [["A", "B"]]}}, "Unknown satellites"),
            ({"processing": -1}, "greater than or equal"),
        ):
            response = self.client.post("/analyze/latency", json={**valid, **change})
            self.assertEqual(response.status_code, 422, message)
            self.assertIn(message, response.text)
        with mock.patch.object(limits, "MAX_LINKED_SATELLITES", 7):
            response = self.client.post("/analyze/latency", json=valid)
        self.assertEqual(response.status_code, 422)
        self.assertIn("Too many satellites with crosslinks", response.text)
        with mock.patch.object(limits, "MAX_LINKED_SATELLITES", 1):
            response = self.client.post("/analyze/latency", json=valid)
        self.assertIn("Too many relay satellites", response.text)
