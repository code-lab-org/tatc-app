import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import pandas as pd
from pydantic import ValidationError
from tatc.analysis import (
    collect_downlinks,
    compute_command_times,
    compute_latencies,
    schedule_tasks,
)
from tatc.schemas import (
    Agility,
    CircularOrbit,
    GroundStation,
    Instrument,
    LimbSounder,
    Satellite,
    WalkerConstellation,
)

from tatc_app import limits
from tatc_app.generation.schemas import PointGenerator, PointGeneratorMethod
from tatc_app.tasking.router import resolve_requests
from tatc_app.tasking.schemas import (
    ImagingRequest,
    RequestStatus,
    TaskingAnalysisRequest,
    TaskingAnalysisResult,
)

from .base import TatcTestCase

START = datetime(2026, 7, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
CAMERA = Instrument(name="Camera", field_of_regard=60)
LIMB = LimbSounder(
    name="Limb",
    scan_elevations=[10e3, 50e3],
    scan_azimuth=0,
    scan_duration=timedelta(seconds=20),
)
WALKER = WalkerConstellation(
    name="Walker",
    orbit=CircularOrbit(mean_altitude=600e3, inclination=60, epoch=START),
    number_satellites=4,
    number_planes=2,
    instruments=[CAMERA],
)
STATIONS = [
    GroundStation(name="North", latitude=60, longitude=20, min_elevation_angle=5),
    GroundStation(name="South", latitude=-50, longitude=-70, min_elevation_angle=5),
]
# places close together, of which a satellite images few in a pass
CLUSTER = [
    ImagingRequest(
        name=f"Place {i}{j}", latitude=40 + i, longitude=10 + j, priority=1 + i % 3
    )
    for i in range(5)
    for j in range(5)
]
POLE = ImagingRequest(name="Pole", latitude=89, longitude=0)


def tasking_request(requests, **options) -> TaskingAnalysisRequest:
    options.setdefault("satellites", [WALKER])
    options.setdefault("end", START + 12 * HOUR)
    return TaskingAnalysisRequest(requests=requests, start=START, **options)


class TestTaskingRequest(unittest.TestCase):
    def test_rejects_invalid(self):
        sounder = Satellite(
            name="Sounder",
            orbit=WALKER.orbit,
            instruments=[LIMB],
        )
        for requests, options, message in (
            ([], {}, "At least one request"),
            ([POLE], {"satellites": [sounder]}, "sounder"),
            ([POLE], {"command_delay": 60}, "requires ground stations"),
            ([POLE], {"stations": STATIONS[:1] * 2}, "must be unique"),
            ([POLE], {"agility": {}}, "maximum rate"),
            ([POLE], {"dwell": 0}, "greater than 0"),
            ([POLE], {"max_images_per_orbit": 0}, "greater than or equal to 1"),
            ([POLE] * (limits.MAX_TASKING_REQUESTS + 1), {}, "Too many requests"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValidationError, message):
                    tasking_request(requests, **options)

    def test_request_expires_after_onset(self):
        with self.assertRaisesRegex(ValidationError, "expire after"):
            ImagingRequest(latitude=0, longitude=0, onset=START, expires=START)

    def test_resolves_repeated_places(self):
        self.assertEqual(len(resolve_requests([POLE, POLE])), 2)


class TestTasking(TatcTestCase):
    def analyze(self, requests, **options) -> TaskingAnalysisResult:
        return self.analysis_result(
            "/analyze/tasking",
            tasking_request(requests, **options),
            TaskingAnalysisResult,
        )

    def check_schedule(self, result, expected):
        """
        Checks the images are those of a schedule of the library.
        """
        self.assertGreater(len(expected), 0)
        self.assertEqual(
            [(i.request, i.satellite) for i in result.images],
            list(zip(expected["request"], expected["satellite"])),
        )
        for image, (_, row) in zip(result.images, expected.iterrows()):
            self.assertLess(abs(image.start - row["start"]), timedelta(seconds=0.01))
            self.assertAlmostEqual(image.off_nadir, row["off_nadir"], places=2)
            self.assertAlmostEqual(
                image.slew_time, row["slew_time"].total_seconds(), places=1
            )

    def test_matches_library(self):
        agility = Agility(max_rate=0.5, max_acceleration=0.1, settle_time=5)
        for order, limit in (("priority", None), ("flexibility", 3)):
            with self.subTest(order=order):
                result = self.analyze(
                    CLUSTER + [POLE],
                    agility=agility,
                    dwell=20,
                    order=order,
                    max_images_per_orbit=limit,
                )
                expected = schedule_tasks(
                    WALKER.generate_members(),
                    resolve_requests(CLUSTER + [POLE]),
                    START,
                    START + 12 * HOUR,
                    agility,
                    dwell=timedelta(seconds=20),
                    order=order,
                    max_images_per_orbit=limit,
                ).observations
                self.check_schedule(result, expected)

    def test_outcomes_and_summary(self):
        result = self.analyze(CLUSTER + [POLE], agility=Agility(max_rate=0.1))
        summary = result.summary
        statuses = [f.properties["status"] for f in result.requests.features]
        imaged = {image.request for image in result.images}
        self.assertEqual(statuses[-1], RequestStatus.unreachable)
        self.assertIn(RequestStatus.crowded, statuses)
        for i, status in enumerate(statuses):
            self.assertEqual(status == RequestStatus.imaged, i in imaged)
        self.assertEqual(summary.requests, 26)
        self.assertEqual(summary.imaged, len(imaged))
        self.assertEqual(summary.reachable, 25)
        self.assertAlmostEqual(summary.completion, len(imaged) / 26)
        requests = CLUSTER + [POLE]
        self.assertAlmostEqual(
            summary.priority_share,
            sum(requests[i].priority for i in imaged)
            / sum(request.priority for request in requests),
        )
        self.assertEqual([p.priority for p in summary.priorities], [3, 2, 1])
        self.assertEqual(sum(p.requests for p in summary.priorities), 26)
        self.assertEqual(sum(p.imaged for p in summary.priorities), len(imaged))
        self.assertEqual(sum(s.images for s in summary.satellites), len(imaged))
        self.assertEqual(
            sum(s.opportunities for s in summary.satellites),
            len(result.opportunities.start),
        )
        waits = [(image.end - START).total_seconds() for image in result.images]
        self.assertAlmostEqual(summary.wait.mean, sum(waits) / len(waits), places=1)
        self.assertIsNone(summary.delivered)
        self.assertIsNone(result.contacts)

    def test_faster_turns_image_more(self):
        slow, fast = (
            self.analyze(CLUSTER, agility=Agility(max_rate=rate)).summary.imaged
            for rate in (0.05, 3)
        )
        self.assertLess(slow, fast)

    def test_windows(self):
        place = {"latitude": 45, "longitude": 10}
        result = self.analyze(
            [
                ImagingRequest(**place),
                ImagingRequest(**place, onset=START + 6 * HOUR),
                ImagingRequest(**place, expires=START + timedelta(seconds=1)),
                ImagingRequest(**place, onset=START - 6 * HOUR),
            ]
        )
        images = {image.request: image for image in result.images}
        self.assertEqual(set(images), {0, 1, 3})
        self.assertGreaterEqual(images[1].start, START + 6 * HOUR)
        self.assertLess(images[0].start, START + 6 * HOUR)
        # waits begin with the window, but not before the analysis
        onsets = [
            datetime.fromisoformat(f.properties["onset"])
            for f in result.requests.features
        ]
        self.assertEqual(onsets, [START, START + 6 * HOUR, START, START])
        expected = sum((images[i].end - onsets[i]).total_seconds() for i in (0, 1, 3))
        self.assertAlmostEqual(result.summary.wait.mean, expected / 3, places=1)

    def test_ground_stations(self):
        delay = timedelta(minutes=10)
        result = self.analyze(CLUSTER, stations=STATIONS, command_delay=delay)
        members = WALKER.generate_members()
        period = (START, START + 12 * HOUR)
        contacts = collect_downlinks(STATIONS, members, *period)
        expected = schedule_tasks(
            members,
            resolve_requests(CLUSTER),
            *period,
            Agility(max_rate=1),
            dwell=timedelta(seconds=10),
            uplinks=contacts,
            command_delay=delay,
        ).observations
        self.check_schedule(result, expected)
        commanded = compute_command_times(
            expected["satellite"], [START] * len(expected), contacts, delay=delay
        )
        latencies = compute_latencies(expected, contacts, keep=["request"])
        delivered = dict(zip(latencies["request"], latencies["downlinked"]))
        for image, time in zip(result.images, commanded):
            self.assertLess(abs(image.commanded - time), timedelta(seconds=0.01))
            self.assertGreaterEqual(image.commanded, START + delay)
            self.assertLessEqual(image.commanded, image.start)
            downlinked = delivered.get(image.request)
            if downlinked is None or pd.isna(downlinked):
                self.assertIsNone(image.delivered)
            else:
                self.assertLess(
                    abs(image.delivered - downlinked), timedelta(seconds=0.01)
                )
                self.assertGreaterEqual(image.delivered, image.end)
        self.assertEqual(
            result.summary.delivered,
            sum(image.delivered is not None for image in result.images),
        )
        self.assertEqual(result.contacts.targets, ["North", "South"])
        packets = self.get_json(f"/analyze/tasking/{self.task_id}/czml")
        ids = {packet["id"] for packet in packets}
        self.assertLessEqual({"gs/North", "gs/South"}, ids)

    def test_satellite_without_contacts(self):
        # (one over the equator never passes the station, by which it would
        # receive requests, although it has opportunities)
        equatorial = Satellite(
            name="Equatorial",
            orbit=CircularOrbit(mean_altitude=600e3, inclination=0, epoch=START),
            instruments=[CAMERA],
        )
        place = ImagingRequest(latitude=0, longitude=0)
        self.assertGreater(
            len(self.analyze([place], satellites=[equatorial]).images), 0
        )
        result = self.analyze([place], satellites=[equatorial], stations=STATIONS[:1])
        self.assertEqual(
            result.requests.features[0].properties["status"], RequestStatus.unreachable
        )
        self.assertEqual(result.contacts.start, [])
        self.assertEqual(result.summary.delivered, 0)
        # others are not kept from their images
        result = self.analyze(
            CLUSTER + [place], satellites=[equatorial, WALKER], stations=STATIONS[:1]
        )
        images = {image.satellite for image in result.images}
        self.assertGreater(len(images), 0)
        self.assertNotIn("Equatorial", images)

    def test_no_images(self):
        result = self.analyze([POLE], stations=STATIONS)
        self.assertEqual(result.images, [])
        self.assertEqual(result.summary.completion, 0)
        self.assertEqual(result.summary.delivered, 0)
        self.assertIsNone(result.summary.wait)
        self.assertIsNone(result.summary.slew_time)
        self.assertIsNone(result.summary.satellites[0].off_nadir)
        self.get_json(f"/analyze/tasking/{self.task_id}/czml")

    def test_leaves_out_sounders(self):
        both = Satellite(name="Both", orbit=WALKER.orbit, instruments=[LIMB, CAMERA])
        result = self.analyze(CLUSTER, satellites=[both])
        self.assertGreater(len(result.images), 0)
        self.assertEqual({image.instrument for image in result.images}, {"Camera"})

    def test_animation(self):
        result = self.analyze(CLUSTER + [POLE])
        packets = {
            packet["id"]: packet
            for packet in self.get_json(f"/analyze/tasking/{self.task_id}/czml")
        }
        image = result.images[0]
        point = packets[f"tgt/{image.request}"]
        colors = point["point"]["color"]
        self.assertEqual(point["name"], CLUSTER[image.request].name)
        self.assertEqual(len(colors), 2)
        self.assertEqual(
            colors[0]["interval"].split("/")[1], colors[1]["interval"].split("/")[0]
        )
        self.assertIsInstance(packets["tgt/25"]["point"]["color"], dict)
        self.assertIn(f"link/tgt/{image.request}/{image.satellite}", packets)

    def test_grid(self):
        grid = PointGenerator(
            method=PointGeneratorMethod.fibonacci_lattice, distance=2000e3
        )
        result = self.analyze(grid)
        self.assertGreater(result.summary.requests, 100)
        self.assertEqual(result.summary.requests, len(result.requests.features))
        self.assertGreater(result.summary.imaged, 0)

    def test_grid_across_the_antimeridian(self):
        ring = [[170, -10], [190, -10], [190, 10], [170, 10], [170, -10]]
        result = self.analyze(
            PointGenerator(
                method=PointGeneratorMethod.equally_spaced,
                distance=500e3,
                mask={"type": "Polygon", "coordinates": [ring]},
            )
        )
        longitudes = [f.geometry.coordinates[0] for f in result.requests.features]
        self.assertTrue(all(170 <= abs(x) <= 180 for x in longitudes), longitudes)
        self.assertLess(min(longitudes), 0)
        self.assertGreater(max(longitudes), 0)
        self.assertGreater(result.summary.imaged, 0)

    def test_limits(self):
        def post(request) -> str:
            response = self.client.post(
                "/analyze/tasking", json=request.model_dump(mode="json", by_alias=False)
            )
            self.assertEqual(response.status_code, 422, response.text)
            return json.dumps(response.json())

        grid = PointGenerator(
            method=PointGeneratorMethod.fibonacci_lattice, distance=300e3
        )
        self.assertIn("Too many requests", post(tasking_request(grid)))
        with mock.patch.object(limits, "MAX_TASKING_LOAD", 10):
            self.assertIn("Too much to schedule", post(tasking_request(CLUSTER)))

    def test_save_run(self):
        request = tasking_request(CLUSTER)
        summary = self.analysis_result("/analyze/tasking", request)["summary"]
        response = self.client.post(
            "/runs",
            json={
                "name": "Tasking",
                "analysis": "tasking",
                "taskId": self.task_id,
                "design": {"satellites": []},
                "request": request.model_dump(mode="json", by_alias=False),
                "summary": summary,
            },
        )
        self.assertIn(response.status_code, (200, 201), response.text)
        self.assertEqual(response.json()["summary"]["imaged"], summary["imaged"])
