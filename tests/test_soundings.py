import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box
from tatc.analysis import (
    collect_limb_soundings,
    collect_occultations,
    collect_reflections,
    collect_sounding_observations,
)
from tatc.catalog import get_transmitters
from tatc.schemas import (
    CircularOrbit,
    LimbSounder,
    OccultationReceiver,
)
from tatc.schemas import Point as TatcPoint
from tatc.schemas import (
    PointedInstrument,
    ReflectometryReceiver,
    Satellite,
    WalkerConstellation,
)

from tatc_app import limits
from tatc_app.analysis.schemas import EventResponseOptions, MemberValueOptions
from tatc_app.coverage.schemas import CoverageAnalysisRequest, SufficiencyOptions
from tatc_app.generation.schemas import (
    CellGenerator,
    PointGenerator,
    PointGeneratorMethod,
)
from tatc_app.soundings.router import get_windows
from tatc_app.soundings.schemas import (
    SoundingAnalysisRequest,
    SoundingAnalysisResult,
    SoundingKind,
    SoundingSource,
)
from tatc_app.soundings.tasks import (
    collect_soundings,
    count_soundings,
    find_in_region,
)

from .base import TatcTestCase

START = datetime(2026, 7, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
STEP = timedelta(seconds=60)
ORBIT = CircularOrbit(mean_altitude=550e3, inclination=60, epoch=START)

LIMB = LimbSounder(
    name="Limb",
    scan_azimuth=0,
    scan_elevations=[10e3, 50e3, 90e3],
    scan_duration=timedelta(seconds=20),
    cycle_period=timedelta(seconds=35),
)
OCCULTATION = OccultationReceiver(name="RO", constellations=["gps"])
REFLECTOMETRY = ReflectometryReceiver(name="Mirror", constellations=["gps"])
CAMERA = PointedInstrument(
    name="Camera", cross_track_field_of_view=30, along_track_field_of_view=1
)


def satellite(*instruments, name="Sat") -> Satellite:
    return Satellite(name=name, orbit=ORBIT, instruments=list(instruments))


def sounding_request(*satellites, hours=6, **options) -> SoundingAnalysisRequest:
    options.setdefault(
        "points",
        PointGenerator(method=PointGeneratorMethod.fibonacci_lattice, distance=1500e3),
    )
    options.setdefault("cells", CellGenerator(distance=3000e3))
    return SoundingAnalysisRequest(
        satellites=list(satellites), start=START, end=START + hours * HOUR, **options
    )


class TestCollectSoundings(unittest.TestCase):
    """
    The soundings of windows are those of the whole period.
    """

    def collect(self, instrument, windows, end) -> pd.DataFrame:
        return pd.concat(
            collect_soundings(
                satellite(CAMERA, instrument), 1, START, end, *window, STEP
            )
            for window in windows
        ).reset_index(drop=True)

    def check(self, found, expected, times=("start", "time", "end")):
        self.assertGreater(len(expected), 0)
        self.assertEqual(len(found), len(expected))
        for column in times:
            difference = pd.to_datetime(found[column], utc=True) - pd.to_datetime(
                expected[column], utc=True
            )
            self.assertLess(difference.abs().max(), timedelta(milliseconds=10), column)

    def test_occultations(self):
        end = START + 12 * HOUR
        # (halves that end while some occultations last)
        half = START + 6 * HOUR
        found = self.collect(OCCULTATION, [(START, half), (half, end)], end)
        expected = collect_occultations(
            satellite(OCCULTATION), get_transmitters(["gps"], START), START, end
        )
        # (their ends are found to within a step, which depends on the window)
        self.check(found, expected, times=["time"])
        for column in ("start", "end"):
            difference = found[column] - expected[column]
            self.assertLess(difference.abs().max(), timedelta(seconds=10))
        self.assertEqual(list(found["transmitter"]), list(expected["transmitter"]))
        self.assertEqual(list(found["rising"]), list(expected["is_rising"].astype(int)))

    def test_limb(self):
        end = START + 2 * HOUR
        with mock.patch("tatc_app.soundings.router.WINDOW", HOUR):
            windows = list(get_windows(START, end, LIMB.get_cycle_period()))
        # a whole number of cycles, so that scans keep their phase
        self.assertEqual(len(windows), 3)
        self.assertEqual((windows[0][1] - START) % LIMB.cycle_period, timedelta(0))
        self.assertEqual(windows[-1][1], end)
        found = self.collect(LIMB, windows, end)
        self.check(found, collect_limb_soundings(satellite(LIMB), START, end))
        self.assertTrue((found["rising"] == -1).all())

    def test_reflections(self):
        end = START + 2 * HOUR
        found = self.collect(
            REFLECTOMETRY, [(START, START + HOUR), (START + HOUR, end)], end
        )
        expected = collect_reflections(
            satellite(REFLECTOMETRY),
            get_transmitters(["gps"], START),
            START,
            end,
            time_step=STEP,
        )
        self.check(found, expected, times=["time"])
        self.assertTrue(((found["end"] - found["start"]) == STEP).all())
        np.testing.assert_allclose(found["latitude"], expected.geometry.y, atol=1e-9)

    def test_windows_of_long_units(self):
        self.assertEqual(
            list(get_windows(START, START + 60 * HOUR, 48 * HOUR)),
            [
                (START, START + 48 * HOUR),
                (START + 48 * HOUR, START + 60 * HOUR),
            ],
        )


class TestCountSoundings(unittest.TestCase):
    def test_region_across_the_antimeridian(self):
        soundings = pd.DataFrame(
            {"longitude": [175.0, -175.0, -165.0, 0.0], "latitude": [0.0] * 4}
        )
        for region in (
            [box(170, -10, 190, 10)],
            [box(-190, -10, -170, 10)],
            [box(170, -10, 180, 10), box(-180, -10, -170, 10)],
        ):
            cells = gpd.GeoDataFrame(geometry=region, crs="EPSG:4326")
            self.assertEqual(
                find_in_region(soundings, cells).tolist(), [True, True, False, False]
            )

    def test_counts(self):
        soundings = pd.DataFrame(
            {
                "source": [0, 0, 1],
                "time": [0.0, 3 * 3600, 6 * 3600],
                "longitude": [0.0, 90.0, 0.0],
                "latitude": [-85.0, 5.0, 45.0],
                "rising": [1, 0, -1],
            }
        )
        sources = [
            SoundingSource(satellite="A", instrument="RO", kind="occultation"),
            SoundingSource(satellite="B", instrument="Limb", kind="limb"),
            SoundingSource(satellite="C", instrument="Limb", kind="limb"),
        ]
        epoch = START + 12 * HOUR
        counts = count_soundings(
            soundings,
            sources,
            np.array([False, True, True]),
            100e3,
            epoch,
            epoch + 12 * HOUR,
        )
        self.assertEqual((counts.total, counts.in_region), (3, 2))
        self.assertEqual(counts.per_day, 4)
        self.assertEqual([s.soundings for s in counts.sources], [2, 1, 0])
        self.assertEqual([s.in_region for s in counts.sources], [1, 1, 0])
        self.assertEqual([s.rising for s in counts.sources], [1, None, None])
        # 5 degrees and 45 degrees north, at 21:00 and 18:00 local time
        self.assertEqual(np.flatnonzero(counts.latitude_shares).tolist(), [9, 13])
        self.assertEqual(np.flatnonzero(counts.local_time_shares).tolist(), [18, 21])
        self.assertEqual(sum(counts.local_time_shares), 1)

    def test_no_soundings(self):
        counts = count_soundings(
            pd.DataFrame(columns=["source", "time", "longitude", "latitude", "rising"]),
            [],
            np.zeros(0, dtype=bool),
            100e3,
            START,
            START + HOUR,
        )
        self.assertEqual((counts.total, counts.per_day), (0, 0))
        self.assertEqual(sum(counts.latitude_shares), 0)


class TestSoundings(TatcTestCase):
    path = "/analyze/soundings"

    def analyze(self, request) -> SoundingAnalysisResult:
        return self.analysis_result(self.path, request, SoundingAnalysisResult)

    def test_every_kind(self):
        # the observations are those of the library, by each kind of sounder
        points = [
            TatcPoint(id=i, latitude=latitude, longitude=longitude)
            for i, (latitude, longitude) in enumerate(
                (y, x) for y in range(-60, 61, 30) for x in range(-180, 180, 30)
            )
        ]
        radius = 1000e3
        result = self.analyze(
            sounding_request(
                satellite(CAMERA, LIMB, OCCULTATION), points=points, radius=radius
            )
        )
        soundings = result.soundings
        self.assertEqual(
            [s.kind for s in soundings.sources],
            [SoundingKind.limb, SoundingKind.occultation],
        )
        self.assertEqual(soundings.time, sorted(soundings.time))
        self.assertEqual(result.summary.soundings.total, len(soundings.time))
        self.assertEqual(result.summary.soundings.in_region, len(soundings.time))
        for i, source in enumerate(soundings.source):
            occultation = source == 1
            self.assertEqual(soundings.transmitter[i] >= 0, occultation)
            self.assertEqual(soundings.rising[i] >= 0, occultation)
        expected = collect_sounding_observations(
            points,
            satellite(LIMB, OCCULTATION),
            START,
            START + 6 * HOUR,
            radius=radius,
            transmitters=get_transmitters(["gps"], START),
        )["target_hash"].value_counts()
        self.assertGreater(len(expected), 0)
        for feature in result.points.features:
            self.assertEqual(
                feature.properties["soundings"],
                expected.get(feature.properties["target_hash"], 0),
            )
            # (some overlap in time)
            self.assertLessEqual(
                feature.properties["samples"], feature.properties["soundings"]
            )
        # the mean of the points of a cell
        cell = next(
            c
            for c in result.cells.features
            if c.properties["cell_id"] in result.cell_targets
        )
        targets = result.cell_targets[cell.properties["cell_id"]]
        self.assertAlmostEqual(
            cell.properties["soundings"],
            np.mean(
                [result.points.features[i].properties["soundings"] for i in targets]
            ),
        )
        # animated, with footprints of its camera only
        track = result.tracks.tracks[0]
        self.assertEqual(
            [bool(i.footprints) for i in track.instruments], [True, False, False]
        )
        packets = self.get_json(f"{self.path}/{self.task_id}/czml")
        self.assertIn("sat/Sat", [packet["id"] for packet in packets])

    def test_reflections(self):
        result = self.analyze(
            sounding_request(
                satellite(REFLECTOMETRY), hours=1, reflection_step=timedelta(seconds=30)
            )
        )
        # four at once, every 30 seconds
        self.assertEqual(result.summary.soundings.total, 4 * 120)
        self.assertEqual(set(result.soundings.rising), {-1})
        self.assertLessEqual(max(abs(y) for y in result.soundings.latitude), 90)

    def test_region_and_options(self):
        request = sounding_request(
            WalkerConstellation(
                name="Fleet",
                orbit=ORBIT,
                instruments=[LIMB],
                number_satellites=2,
                number_planes=2,
            ),
            points=PointGenerator(
                method=PointGeneratorMethod.equally_spaced,
                distance=1000e3,
                mask=box(-60, -30, 60, 30).__geo_interface__,
            ),
            cells=CellGenerator(
                distance=2000e3, mask=box(-60, -30, 60, 30).__geo_interface__
            ),
            radius=300e3,
            sufficiency=SufficiencyOptions(decorrelation_time=3 * HOUR),
            event_response=EventResponseOptions(deadline=3 * HOUR),
            member_value=MemberValueOptions(),
        )
        summary = self.analyze(request).summary
        counts = summary.soundings
        self.assertLess(counts.in_region, counts.total)
        self.assertAlmostEqual(counts.per_day, 4 * counts.in_region)
        # (bands from 30 degrees south to 30 degrees north)
        self.assertEqual(
            sum(counts.latitude_shares[:6] + counts.latitude_shares[12:]), 0
        )
        self.assertAlmostEqual(sum(counts.latitude_shares), 1)
        self.assertIsNotNone(summary.sufficiency)
        self.assertGreater(summary.event_response.within_deadline, 0)
        value = summary.member_value
        self.assertAlmostEqual(value.design.observed, summary.observed)
        self.assertEqual(len(value.members), 2)
        for member in value.members:
            self.assertLess(member.without.observed, summary.observed)

    def test_none_near_points(self):
        # a low inclination does not sound the poles
        orbit = CircularOrbit(mean_altitude=550e3, inclination=10, epoch=START)
        result = self.analyze(
            sounding_request(
                Satellite(name="Sat", orbit=orbit, instruments=[LIMB]),
                hours=1,
                points=[TatcPoint(id=0, latitude=90, longitude=0)],
                event_response=EventResponseOptions(),
                member_value=MemberValueOptions(),
            )
        )
        self.assertEqual(result.summary.observed, 0)
        self.assertEqual(result.points.features[0].properties["soundings"], 0)

    def test_excluded_members(self):
        result = self.analyze(
            sounding_request(
                satellite(LIMB, name="A"),
                satellite(LIMB, name="B"),
                hours=1,
                exclude_members=["A"],
            )
        )
        self.assertEqual([s.satellite for s in result.soundings.sources], ["B"])

    def post(self, request) -> str:
        response = self.client.post(
            self.path,
            content=request.model_dump_json(),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 422, response.text)
        return response.json()["detail"]

    def test_constellations(self):
        for names, message in (
            ([], "no constellations"),
            (["landsat"], "not a navigation"),
        ):
            receiver = OccultationReceiver(name="RO", constellations=names)
            detail = self.post(sounding_request(satellite(receiver)))
            self.assertIn(message, detail)
            self.assertIn("'RO' of 'Sat'", detail)

    def test_limits(self):
        request = sounding_request(satellite(REFLECTOMETRY, LIMB))
        with mock.patch.object(limits, "MAX_SOUNDINGS", 100):
            self.assertIn("Too many soundings: about 2,057", self.post(request))
        with mock.patch.object(limits, "MAX_SOUNDING_OBSERVATIONS", 10):
            self.assertIn("Too many observations", self.post(request))

    def test_limit_of_a_region(self):
        # the estimate is of points all over the globe, but these are those of the
        # soundings
        short = {"hours": 0.2, "radius": 1000e3}
        soundings = self.analyze(sounding_request(satellite(LIMB), **short)).soundings
        points = [
            TatcPoint(id=i, longitude=x, latitude=y)
            for i, (x, y) in enumerate(zip(soundings.longitude, soundings.latitude))
        ]
        request = sounding_request(satellite(LIMB), points=points, **short)
        observed = sum(
            f.properties["soundings"] for f in self.analyze(request).points.features
        )
        with mock.patch.object(limits, "MAX_SOUNDING_OBSERVATIONS", observed):
            self.analyze(request)
        with mock.patch.object(limits, "MAX_SOUNDING_OBSERVATIONS", observed - 1):
            response = self.client.post(
                self.path,
                content=request.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
            # (the endpoint estimates fewer)
            self.assertEqual(response.status_code, 200, response.text)
            result = self.client.get(f"{self.path}/{response.json()['task_id']}")
        self.assertEqual(result.status_code, 500)
        self.assertIn(
            f"Too many observations of points by soundings: {observed:,}",
            result.json()["detail"],
        )

    def test_invalid_requests(self):
        request = sounding_request(satellite(LIMB)).model_dump(mode="json")
        for changes, message in (
            (
                {
                    "satellites": [
                        satellite(CAMERA, name="Imager").model_dump(mode="json")
                    ]
                },
                "Without any: Imager",
            ),
            ({"radius": 0}, "greater than 0"),
            ({"reflection_step": 0.5}, "greater than or equal"),
            ({"reflection_step": 1.5}, "whole seconds"),
        ):
            with self.subTest(changes=list(changes)):
                response = self.client.post(self.path, json={**request, **changes})
                self.assertEqual(response.status_code, 422)
                self.assertIn(message, response.text)

    def test_save_run(self):
        request = sounding_request(satellite(LIMB), hours=1)
        result = self.analyze(request)
        response = self.client.post(
            "/runs",
            json={
                "name": "Soundings",
                "analysis": "soundings",
                "design": {},
                "task_id": self.task_id,
                "request": request.model_dump(mode="json"),
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        saved = self.get_json("/runs?analysis=soundings")
        run = next(r for r in saved if r["id"] == response.json()["id"])
        self.assertEqual(
            run["summary"]["soundings"]["total"], result.summary.soundings.total
        )
        self.client.delete(f"/runs/{run['id']}")


class TestAnalysesOfViews(TatcTestCase):
    """
    Analyses of the views of instruments skip sounders.
    """

    def request(self, *satellites, **options) -> dict:
        return {
            "satellites": [s.model_dump(mode="json") for s in satellites],
            "start": START.isoformat(),
            "end": (START + 3 * HOUR).isoformat(),
            **options,
        }

    GRID = {
        "points": {"method": "fibonacci_lattice", "distance": 2000e3},
        "cells": {"distance": 5000e3},
    }
    STATION = {"name": "GS", "latitude": 40, "longitude": -105}

    def test_skip_sounders(self):
        # (in the order that instrument indices are most likely to shift)
        mixed = satellite(LIMB, CAMERA, OCCULTATION)
        alone = satellite(CAMERA)
        for path, options, compared in (
            (
                "coverage",
                {**self.GRID, "sample_size": {"max_sample_size": 1e7}},
                "points",
            ),
            ("coincidence", {**self.GRID, "min_platforms": 2}, "points"),
            ("latency", {**self.GRID, "stations": [self.STATION]}, "points"),
            (
                "swaths",
                {
                    "instrument_index": None,
                    "region": box(-60, -30, 60, 30).__geo_interface__,
                    "step": 60,
                },
                "summary",
            ),
            (
                "overflight",
                {"points": [{"id": 0, "latitude": 20, "longitude": 30}]},
                "observations",
            ),
        ):
            with self.subTest(path=path):
                found, expected = (
                    self.analysis_result(
                        f"/analyze/{path}",
                        json.dumps(
                            self.request(s, satellite(CAMERA, name="Other"), **options)
                        ),
                    )
                    for s in (mixed, alone)
                )
                self.assertEqual(found[compared], expected[compared])
                track = found["tracks"]["tracks"][0]
                self.assertEqual(len(track["instruments"]), 3)
                self.assertEqual(track["instruments"][0]["footprints"], [])

    def test_only_sounders(self):
        only = satellite(LIMB, name="Limb Sat")
        for path, options in (
            ("coverage", self.GRID),
            ("coincidence", self.GRID),
            ("latency", {**self.GRID, "stations": [self.STATION]}),
            ("swaths", {}),
            ("overflight", {"points": [{"id": 0, "latitude": 20, "longitude": 30}]}),
            (
                "sweep",
                {
                    "points": self.GRID["points"],
                    "parameters": [
                        {"path": "orbit.mean_altitude", "values": [500e3, 600e3]}
                    ],
                },
            ),
        ):
            with self.subTest(path=path):
                response = self.client.post(
                    f"/analyze/{path}",
                    json=self.request(satellite(CAMERA), only, **options),
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("Only sounders on: Limb Sat", response.text)

    def test_index_of_a_sounder(self):
        request = self.request(satellite(LIMB, CAMERA))
        for index, status in ((0, 422), (1, 200), (None, 200)):
            response = self.client.post(
                "/analyze/swaths", json={**request, "instrument_index": index}
            )
            self.assertEqual(response.status_code, status, response.text)

    def test_tracks(self):
        # orbit tracks (as of the orbit preview) do not need a view
        request = {
            "satellite": satellite(LIMB).model_dump(mode="json"),
            "times": [START.isoformat()],
        }
        for path, status in (("orbit-track", 200), ("ground-track", 422)):
            response = self.client.post(f"/analyze/{path}", json=request)
            self.assertEqual(response.status_code, status, response.text)
        preview = self.analysis_result(
            "/analyze/swaths", json.dumps(self.request(satellite(LIMB), segment=None))
        )
        self.assertEqual(preview["tracks"]["tracks"][0]["name"], "Sat")
        packets = self.get_json(f"/analyze/swaths/{self.task_id}/czml")
        self.assertFalse([p["id"] for p in packets if p["id"].startswith("fp/Sat/0/")])

    def test_unknown_sample_sizes(self):
        # (a sounder has no pixels, but does not count)
        CoverageAnalysisRequest.model_validate(
            self.request(
                satellite(CAMERA, LIMB),
                **self.GRID,
                sample_size={"max_sample_size": 1000},
            )
        )
