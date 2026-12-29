from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
from tatc.analysis import aggregate_observations, collect_observations
from tatc.generation import generate_points_uniform_spacing
from tatc.schemas import (
    Agility,
    CircularOrbit,
    Crosslinks,
    DataGeneration,
    GeosynchronousOrbit,
    GroundStation,
    Instrument,
    Point,
    PointedInstrument,
    RadarStation,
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
from tatc_app.analysis.value import merge_periods
from tatc_app.coincidence.schemas import (
    CoincidenceAnalysisRequest,
    CoincidenceAnalysisResult,
)
from tatc_app.coverage.schemas import (
    CoverageAnalysisRequest,
    CoverageAnalysisResult,
    SampleSizeOptions,
)
from tatc_app.generation.schemas import CellGenerator, PointGenerator
from tatc_app.latency.schemas import (
    DataFlowOptions,
    LatencyAnalysisRequest,
    LatencyAnalysisResult,
)
from tatc_app.matchups.schemas import (
    Flight,
    MatchupAnalysisRequest,
    MatchupAnalysisResult,
    Site,
    Waypoint,
)
from tatc_app.satellites import generate_members
from tatc_app.tasking.schemas import (
    ImagingRequest,
    TaskingAnalysisRequest,
    TaskingAnalysisResult,
)
from tatc_app.utils.serialization import empty_frame

from .base import TatcTestCase

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def coverage_metrics(summary) -> dict:
    """Gets the metrics of the summary of a coverage analysis."""
    return {
        "observed": summary.observed,
        "revisited": summary.revisited,
        "revisit": summary.revisit and summary.revisit.mean,
        **response_metrics(summary),
    }


def latency_metrics(summary) -> dict:
    """Gets the metrics of the summary of a latency analysis."""
    return {
        "downlinked": summary.downlinked,
        "latency": summary.latency and summary.latency.mean,
        **(
            {} if summary.data_flow is None else {"volume": summary.data_flow.delivered}
        ),
        **response_metrics(summary),
    }


def response_metrics(summary) -> dict:
    """Gets the metrics of the event response of a summary, if assessed."""
    response = summary.event_response
    if response is None:
        return {}
    return {
        "responded": response.responded,
        "response": response.response and response.response.mean,
        "within_deadline": response.within_deadline,
    }


def tasking_metrics(summary) -> dict:
    """Gets the metrics of the summary of a tasking analysis."""
    delivered = summary.delivered
    return {
        "priority_share": summary.priority_share,
        "imaged": summary.completion,
        "reachable": summary.reachable / summary.requests,
        "wait": summary.wait and summary.wait.mean,
        **(
            {}
            if delivered is None
            else {
                "delivered": delivered / summary.requests,
                "response": summary.response and summary.response.mean,
            }
        ),
    }


def matchup_metrics(summary) -> dict:
    """Gets the metrics of the summary of a matchup analysis."""
    metrics = {}
    if summary.sites:
        metrics["matched_sites"] = summary.matched_sites / summary.sites
        metrics["site_matchups_per_day"] = summary.site_matchups_per_day
        metrics["site_interval"] = summary.site_interval and summary.site_interval.mean
    if summary.radars:
        metrics["matched_radars"] = summary.matched_radars / summary.radars
        metrics["radar_matchups_per_day"] = summary.radar_matchups_per_day
    if summary.flights:
        metrics["flight_share"] = summary.flight_share
        metrics["flight_matchups"] = summary.flight_matchups
    return metrics


class MemberValueTestCase(TatcTestCase):
    """
    The value of each member is the same as of analyses of the design without it.
    """

    def setUp(self):
        super().setUp()
        self.constellation = WalkerConstellation(
            name="W",
            orbit=CircularOrbit(mean_altitude=800e3, inclination=60, epoch=START),
            instruments=[Instrument(name="I", field_of_regard=110.0)],
            number_satellites=4,
            number_planes=2,
        )
        self.satellite = Satellite(
            name="S",
            orbit=CircularOrbit(mean_altitude=600e3, inclination=97, epoch=START),
            instruments=[Instrument(name="J", field_of_regard=100.0)],
        )
        self.stations = [
            GroundStation(name="Svalbard", latitude=78.23, longitude=15.4),
            GroundStation(name="Wallops", latitude=37.9, longitude=-75.5),
        ]
        self.relays = [
            Relay(
                # (of the same name as a station)
                name=name,
                satellites=[
                    Satellite(
                        name=f"{name} satellite",
                        orbit=GeosynchronousOrbit(longitude=longitude, epoch=START),
                    )
                ],
            )
            for name, longitude in (("Wallops", -120), ("East", 60))
        ]

    def options(self, **options) -> dict:
        return {
            "satellites": [self.constellation, self.satellite],
            "start": START,
            "end": START + timedelta(hours=8),
            "points": PointGenerator(method="equally_spaced", distance=4000e3),
            "cells": CellGenerator(method="equally_spaced", distance=8000e3),
            "event_response": EventResponseOptions(deadline=2 * HOUR),
            **options,
        }

    def coverage(self, **options):
        return self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(**self.options(**options)),
            CoverageAnalysisResult,
        ).summary

    def coincidence(self, **options):
        return self.analysis_result(
            "/analyze/coincidence",
            CoincidenceAnalysisRequest(
                **self.options(**{"max_time_difference": HOUR, **options})
            ),
            CoincidenceAnalysisResult,
        ).summary

    def latency(self, **options):
        return self.analysis_result(
            "/analyze/latency",
            LatencyAnalysisRequest(
                **self.options(**{"stations": self.stations, **options})
            ),
            LatencyAnalysisResult,
        ).summary

    def tasking(self, **options):
        return self.analysis_result(
            "/analyze/tasking",
            TaskingAnalysisRequest(
                **{
                    "satellites": [self.constellation, self.satellite],
                    "start": START,
                    "end": START + timedelta(hours=12),
                    "agility": Agility(max_rate=0.1),
                    # places close together, of which a satellite images few in a
                    # pass, some of them for a time
                    "requests": [
                        ImagingRequest(
                            latitude=40 + i,
                            longitude=10 + j,
                            priority=1 + i % 3,
                            onset=START + 2 * HOUR if j == 1 else None,
                            expires=START + 7 * HOUR if j == 2 else None,
                        )
                        for i in range(6)
                        for j in range(5)
                    ],
                    **options,
                }
            ),
            TaskingAnalysisResult,
        ).summary

    def matchups(self, **options):
        return self.analysis_result(
            "/analyze/matchups",
            MatchupAnalysisRequest(
                **{
                    "satellites": [self.constellation, self.satellite],
                    "start": START,
                    "end": START + timedelta(hours=12),
                    **options,
                }
            ),
            MatchupAnalysisResult,
        ).summary

    def assert_metrics(self, actual, expected: dict, message: str) -> None:
        actual = actual.model_dump()
        for name, value in expected.items():
            if value is None:
                self.assertIsNone(actual[name], f"{message}: {name}")
            else:
                self.assertIsNotNone(actual[name], f"{message}: {name}")
                self.assertAlmostEqual(
                    actual[name],
                    value,
                    # (results serialize times to the nearest millisecond)
                    delta=1e-6 * max(1, abs(value)) + (1e-2 if value > 1 else 0),
                    msg=f"{message}: {name}",
                )
        # the analysis gives no other metric
        others = {k for k, v in actual.items() if v is not None} - set(expected)
        self.assertEqual(others, set(), message)

    def assert_same(self, actual, expected, path: str) -> None:
        """Checks JSON values are the same, but for the rounding of sums."""
        self.assertEqual(type(actual), type(expected), path)
        if isinstance(actual, dict):
            self.assertEqual(set(actual), set(expected), path)
            for key, value in actual.items():
                self.assert_same(value, expected[key], f"{path}.{key}")
        elif isinstance(actual, list):
            self.assertEqual(len(actual), len(expected), path)
            for i, value in enumerate(actual):
                self.assert_same(value, expected[i], f"{path}[{i}]")
        elif isinstance(actual, float):
            self.assertAlmostEqual(
                actual, expected, delta=1e-9 * max(1, abs(actual)), msg=path
            )
        else:
            self.assertEqual(actual, expected, path)

    def assert_member_value(self, analyze, metrics, leave_out="members", **options):
        """
        Checks the value of each member against an analysis without it (of the
        satellites, by excluding them), and returns it.
        """
        # in several tasks, each of a chunk of points
        with mock.patch.object(endpoints, "CHUNK_SIZE", 20):
            summary = analyze(
                member_value=MemberValueOptions(satellites=leave_out), **options
            )
        value = summary.member_value
        self.assert_metrics(value.design, metrics(summary), "design")
        for member in value.members:
            without = dict(options)
            if member.satellites is not None:
                without["exclude_members"] = options.get("exclude_members", []) + (
                    [f"W {i + 1}" for i in range(4)]
                    if member.name == "W"
                    else [member.name]
                )
            else:
                kind = "relays" if member.kind == "relay" else "stations"
                without[kind] = [
                    target
                    for target in options.get(kind, self.stations)
                    if target.name != member.name
                ]
            expected = analyze(**without)
            self.assertIsNone(expected.member_value)
            self.assert_metrics(
                member.without, metrics(expected), f"{member.kind.value} {member.name}"
            )
        return value

    def test_coverage(self):
        value = self.assert_member_value(self.coverage, coverage_metrics)
        self.assertEqual(
            [(m.name, m.kind.value, m.satellites) for m in value.members],
            [(f"W {i + 1}", "satellite", 1) for i in range(4)]
            + [("S", "satellite", 1)],
        )
        # each is worth something
        for member in value.members:
            self.assertLess(member.without.responded, value.design.responded)

    def test_coverage_of_systems(self):
        value = self.assert_member_value(
            self.coverage,
            coverage_metrics,
            "systems",
            event_response=None,
            exclude_members=["W 2"],
        )
        self.assertEqual(
            [(m.name, m.kind.value, m.satellites) for m in value.members],
            [("W", "constellation", 3), ("S", "satellite", 1)],
        )

    def test_coverage_with_sample_size(self):
        pointed = self.satellite.model_copy(
            update={
                "instruments": [
                    PointedInstrument(
                        name="P",
                        field_of_regard=100.0,
                        along_track_field_of_view=2,
                        cross_track_field_of_view=100,
                        along_track_pixels=20,
                        cross_track_pixels=1000,
                    )
                ]
            }
        )
        other = pointed.model_copy(
            update={
                "name": "T",
                "orbit": CircularOrbit(
                    mean_altitude=900e3, inclination=70, epoch=START
                ),
            }
        )
        value = self.assert_member_value(
            lambda **options: self.coverage(
                **{
                    **options,
                    "satellites": [pointed, other],
                    "sample_size": SampleSizeOptions(max_sample_size=3000),
                }
            ),
            coverage_metrics,
        )
        everything = self.coverage(satellites=[pointed, other])
        self.assertLess(value.design.responded, everything.event_response.responded)

    def test_merged_periods(self):
        # the same periods as the observations aggregated by TAT-C
        points = generate_points_uniform_spacing(3000e3)
        observations = collect_observations(
            points,
            [*generate_members(self.constellation), self.satellite],
            START,
            START + 24 * HOUR,
            instrument_index=None,
        )
        for count in (len(observations), 1, 0):
            subset = observations.iloc[:count]
            periods = merge_periods(subset)
            aggregated = aggregate_observations(subset)
            self.assertEqual(len(periods), len(aggregated))
            for column in ("target_hash", "start", "end"):
                self.assertEqual(list(periods[column]), list(aggregated[column]))
            np.testing.assert_array_equal(
                periods["revisit"], aggregated["revisit"].dt.total_seconds()
            )
        # (columns of no type)
        self.assertTrue(merge_periods(empty_frame(subset.columns)).empty)
        # (some overlap)
        self.assertLess(len(merge_periods(observations)), len(observations))

    def test_only_member(self):
        # nothing is observed without the only satellite
        summary = self.coverage(
            satellites=[self.satellite], member_value=MemberValueOptions()
        )
        (member,) = summary.member_value.members
        self.assert_metrics(
            member.without,
            {
                "observed": 0,
                "revisited": 0,
                "revisit": None,
                "responded": 0,
                "response": None,
                "within_deadline": 0,
            },
            "only",
        )
        summary = self.latency(
            satellites=[self.satellite],
            stations=self.stations[:1],
            crosslinks=Crosslinks(),
            member_value=MemberValueOptions(),
        )
        self.assertGreater(summary.member_value.design.downlinked, 0)
        self.assertEqual(len(summary.member_value.members), 2)
        for member in summary.member_value.members:
            self.assert_metrics(
                member.without,
                {
                    "downlinked": 0,
                    "latency": None,
                    "responded": 0,
                    "response": None,
                    "within_deadline": 0,
                },
                member.name,
            )

    def test_coincidence(self):
        self.assert_member_value(self.coincidence, coverage_metrics)

    def test_coincidence_of_systems(self):
        # a constellation does not coincide with itself
        summary = self.coincidence(
            platforms="systems", member_value=MemberValueOptions(satellites="systems")
        )
        self.assertGreater(summary.member_value.design.observed, 0)
        for member in summary.member_value.members:
            self.assertEqual(member.without.observed, 0)
        # but the rest of three systems do with each other
        third = self.satellite.model_copy(
            update={
                "name": "T",
                "orbit": CircularOrbit(
                    mean_altitude=700e3, inclination=30, epoch=START
                ),
            }
        )
        value = self.assert_member_value(
            self.coincidence,
            coverage_metrics,
            "systems",
            platforms="systems",
            satellites=[self.constellation, self.satellite, third],
        )
        self.assertEqual([m.name for m in value.members], ["W", "S", "T"])
        for member in value.members[1:]:
            self.assertGreater(member.without.observed, 0)

    def test_latency(self):
        value = self.assert_member_value(self.latency, latency_metrics)
        self.assertEqual(
            [(m.name, m.kind.value) for m in value.members[-2:]],
            [("Svalbard", "ground_station"), ("Wallops", "ground_station")],
        )

    def test_latency_with_relays(self):
        value = self.assert_member_value(
            self.latency,
            latency_metrics,
            "systems",
            relays=self.relays,
            during_contact="immediate",
            processing=timedelta(minutes=20),
            onboard_processing=timedelta(minutes=5),
        )
        self.assertEqual(
            [(m.name, m.kind.value) for m in value.members],
            [
                ("W", "constellation"),
                ("S", "satellite"),
                ("Svalbard", "ground_station"),
                ("Wallops", "ground_station"),
                ("Wallops", "relay"),
                ("East", "relay"),
            ],
        )

    def test_latency_with_data_flow(self):
        # satellites that generate more than one antenna receives
        communications = SpacecraftCommunications(
            generation=DataGeneration(rate=30e6),
            transmitters=[
                Transmitter(band="X", max_data_rate=100e6),
                Transmitter(band="Ka", link="crosslink", max_data_rate=100e6),
            ],
        )
        resources = SpacecraftResources(storage=200e9)
        for satellite in (self.constellation, self.satellite):
            satellite.communications = communications
            satellite.resources = resources
        for station in self.stations:
            station.communications = StationCommunications(antennas=1)
        self.relays[0].communications = RelayCommunications(antennas=1)
        value = self.assert_member_value(
            self.latency,
            latency_metrics,
            relays=self.relays[:1],
            data_flow=DataFlowOptions(step=60),
            onboard_processing=timedelta(minutes=5),
        )
        self.assertEqual(len(value.members), 8)
        for member in value.members[-3:]:
            self.assertLess(member.without.volume, value.design.volume)
        # nothing is delivered without the only satellite or station
        summary = self.latency(
            satellites=[self.satellite],
            stations=self.stations[:1],
            data_flow=DataFlowOptions(step=60),
            member_value=MemberValueOptions(),
        )
        self.assertEqual(
            [m.without.volume for m in summary.member_value.members], [0, 0]
        )

    def test_data_flow_through_station_of_a_relay(self):
        # a relay whose own ground station has the name of a station
        other = self.satellite.model_copy(update={"name": "T"})
        self.satellite.communications = other.communications = SpacecraftCommunications(
            generation=DataGeneration(rate=1e6),
            transmitters=[
                Transmitter(band="X", max_data_rate=100e6),
                Transmitter(band="Ka", link="crosslink", max_data_rate=100e6),
            ],
        )
        self.relays[0].ground_stations = [self.stations[1]]
        value = self.assert_member_value(
            self.latency,
            latency_metrics,
            satellites=[self.satellite, other],
            stations=self.stations[1:],
            relays=self.relays[:1],
            data_flow=DataFlowOptions(step=60),
        )
        # the relay still delivers data without the station
        station = value.members[2]
        self.assertEqual(station.kind.value, "ground_station")
        self.assertGreater(station.without.volume, 0)

    def test_latency_of_points_never_observed(self):
        # a task (of 20 points) with no observations, near the poles
        self.satellite.orbit = self.constellation.orbit = CircularOrbit(
            mean_altitude=600e3, inclination=10, epoch=START
        )
        value = self.assert_member_value(
            self.latency,
            latency_metrics,
            "systems",
            relays=self.relays,
            points=[
                Point(id=i, latitude=85 if i < 20 else 0, longitude=9 * i - 180)
                for i in range(40)
            ],
        )
        self.assertGreater(value.design.downlinked, 0)

    def test_latency_with_crosslinks(self):
        value = self.assert_member_value(
            self.latency,
            latency_metrics,
            stations=self.stations,
            relays=self.relays[:1],
            crosslinks=Crosslinks(crosslink_time=timedelta(seconds=10)),
        )
        self.assertGreater(value.design.downlinked, 0)

    def test_same_results(self):
        # measuring the value of members changes nothing else
        for path, model, options in (
            ("coverage", CoverageAnalysisRequest, {}),
            ("latency", LatencyAnalysisRequest, {"stations": self.stations}),
        ):
            plain, valued = (
                self.analysis_result(
                    f"/analyze/{path}",
                    model(**self.options(member_value=value, **options)),
                )
                for value in (None, MemberValueOptions())
            )
            self.assertNotIn("member_value", plain["summary"])
            self.assertIsNotNone(valued["summary"].pop("member_value"))
            for key in ("summary", "points", "cells"):
                self.assert_same(plain[key], valued[key], f"{path} {key}")
            self.assertEqual(
                sorted(plain["timeline"]["start"]), sorted(valued["timeline"]["start"])
            )

    def test_invalid_requests(self):
        base = LatencyAnalysisRequest(
            **self.options(stations=self.stations, relays=self.relays)
        ).model_dump(mode="json")
        response = self.client.post(
            "/analyze/latency", json=base | {"memberValue": {"satellites": "planes"}}
        )
        self.assertEqual(response.status_code, 422)
        # five satellites, two stations, and two relays
        with mock.patch.object(limits, "MAX_VALUED_MEMBERS", 8):
            response = self.client.post(
                "/analyze/latency", json=base | {"memberValue": {}}
            )
            self.assertEqual(response.status_code, 422)
            self.assertIn("Too many members", response.text)
            LatencyAnalysisRequest.model_validate(
                base | {"memberValue": {"satellites": "systems"}}
            )

    def test_tasking(self):
        for order, limit in (("priority", None), ("flexibility", 3)):
            with self.subTest(order=order):
                value = self.assert_member_value(
                    self.tasking,
                    tasking_metrics,
                    order=order,
                    max_images_per_orbit=limit,
                )
                self.assertEqual(
                    [m.name for m in value.members],
                    [f"W {i + 1}" for i in range(4)] + ["S"],
                )
                self.assertLess(value.design.imaged, 1)
                self.assertTrue(
                    any(m.without.imaged < value.design.imaged for m in value.members)
                )

    def test_tasking_through_stations(self):
        value = self.assert_member_value(
            self.tasking,
            tasking_metrics,
            "systems",
            stations=self.stations,
            command_delay=timedelta(minutes=20),
        )
        self.assertEqual(
            [(m.name, m.kind.value, m.satellites) for m in value.members],
            [
                ("W", "constellation", 4),
                ("S", "satellite", 1),
                ("Svalbard", "ground_station", None),
                ("Wallops", "ground_station", None),
            ],
        )
        # satellites receive requests later without a station
        self.assertTrue(
            any(m.without.wait != value.design.wait for m in value.members[2:])
        )

    def test_tasking_without_the_only_member(self):
        summary = self.tasking(
            satellites=[self.satellite],
            stations=self.stations[:1],
            member_value=MemberValueOptions(),
        )
        self.assertGreater(summary.imaged, 0)
        self.assertGreater(summary.delivered, 0)
        members = summary.member_value.members
        self.assertEqual([m.name for m in members], ["S", "Svalbard"])
        for member in members:
            # (without the only station, no satellite receives requests)
            self.assert_metrics(
                member.without,
                {
                    "priority_share": 0,
                    "imaged": 0,
                    "delivered": 0,
                    "reachable": 0,
                    "wait": None,
                    "response": None,
                },
                member.name,
            )

    def test_tasking_out_of_reach(self):
        # nothing to lose
        summary = self.tasking(
            requests=[ImagingRequest(latitude=89.9, longitude=0)],
            satellites=[self.constellation],
            stations=self.stations,
            member_value=MemberValueOptions(),
        )
        for member in summary.member_value.members:
            self.assertEqual(member.without, summary.member_value.design)

    def test_tasking_limit(self):
        # each member takes another schedule: 30 requests times 5 satellites times
        # half a day, in 6 schedules
        request = {"member_value": MemberValueOptions()}
        with mock.patch.object(limits, "MAX_TASKING_LOAD", 449):
            self.assertGreater(self.tasking().imaged, 0)
            with self.assertRaisesRegex(AssertionError, "in 6 schedules"):
                self.tasking(**request)
        with mock.patch.object(limits, "MAX_TASKING_LOAD", 450):
            self.assertIsNotNone(self.tasking(**request).member_value)

    def test_matchups(self):
        platforms = {
            "sites": [
                Site(name="Phoenix", latitude=33.4, longitude=-112),
                Site(name="Also Phoenix", latitude=33.4, longitude=-112),
                Site(name="Lerwick", latitude=60.1, longitude=-1.2),
                Site(name="Pole", latitude=89.9, longitude=0),
            ],
            "radars": [RadarStation(name="Flagstaff", latitude=35.2, longitude=-111.6)],
            "flights": [
                Flight(
                    name=f"Flight {i}",
                    waypoints=[
                        Waypoint(latitude=34, longitude=-118),
                        Waypoint(latitude=37, longitude=-97),
                    ],
                    start=START + i * HOUR,
                )
                for i in (1, 4)
            ],
        }
        value = self.assert_member_value(self.matchups, matchup_metrics, **platforms)
        self.assertEqual(len(value.members), 5)
        self.assertGreater(value.design.flight_matchups, 0)
        # matchups are counted of each satellite, so they add up
        for metric in (
            "site_matchups_per_day",
            "radar_matchups_per_day",
            "flight_matchups",
        ):
            total = getattr(value.design, metric)
            lost = [total - getattr(m.without, metric) for m in value.members]
            self.assertAlmostEqual(sum(lost), total, msg=metric)
        value = self.assert_member_value(
            self.matchups,
            matchup_metrics,
            "systems",
            sites=platforms["sites"][:1],
            exclude_members=["W 2"],
        )
        self.assertEqual([m.satellites for m in value.members], [3, 1])

    def test_matchups_without_the_only_member(self):
        summary = self.matchups(
            satellites=[self.satellite],
            sites=[Site(name="Phoenix", latitude=33.4, longitude=-112)],
            member_value=MemberValueOptions(),
        )
        (member,) = summary.member_value.members
        self.assertGreater(summary.member_value.design.site_matchups_per_day, 0)
        self.assert_metrics(
            member.without,
            {"matched_sites": 0, "site_matchups_per_day": 0, "site_interval": None},
            "only",
        )
