import json
from datetime import datetime, timedelta, timezone

import msgpack
import numpy as np
import pandas as pd
from shapely.geometry import box
from tatc.analysis import (
    aggregate_observations,
    collect_observations,
    estimate_sampling_error,
    grid_observations,
    reduce_observations,
)
from tatc.generation import (
    generate_cells_uniform_spacing,
    generate_points_uniform_spacing,
)
from tatc.schemas import (
    GeneralPerturbationsOrbit,
    GeosynchronousOrbit,
    Instrument,
    Point,
    Satellite,
    TwoLineElements,
    WalkerConstellation,
)

from tatc_app.analysis.schemas import EventResponseOptions
from tatc_app.coverage.schemas import (
    CoverageAnalysisRequest,
    CoverageAnalysisResult,
    SufficiencyOptions,
)
from tatc_app.generation.schemas import CellGenerator, PointGenerator
from tatc_app.utils.serialization import from_geojson

from .base import TLE, TatcTestCase


class CoverageAnalysisTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.satellite = WalkerConstellation(
            name="Test",
            orbit=GeneralPerturbationsOrbit.from_tle(TLE),
            instruments=[Instrument(name="Test", field_of_regard=180.0)],
            number_satellites=4,
            number_planes=2,
        )
        self.start = datetime(2022, 6, 1, tzinfo=timezone.utc)
        self.end = datetime(2022, 6, 2, tzinfo=timezone.utc)

    def test_analyze_coverage(self):
        result = self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(
                satellites=[self.satellite],
                colors=["#ff0000"],
                start=self.start,
                end=self.end,
                points=PointGenerator(method="equally_spaced", distance=5000e3),
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
            ),
            CoverageAnalysisResult,
        )
        points = generate_points_uniform_spacing(5000e3)
        cells = generate_cells_uniform_spacing(5000e3)
        members = self.satellite.generate_members()
        expected = reduce_observations(
            aggregate_observations(
                collect_observations(
                    points, members, self.start, self.end, instrument_index=None
                )
            ),
            targets=points,
        )
        # every point is reported, including unobserved ones
        actual = from_geojson(
            result.points.model_dump_json(), timedeltas=["access", "revisit"]
        )
        self.assertEqual(len(actual), len(points))
        merged = actual.merge(
            expected, on="target_hash", suffixes=("", "_expected"), how="outer"
        )
        self.assertEqual(len(merged), len(points))
        self.assertTrue((merged["samples"] == merged["samples_expected"]).all())
        self.assertTrue(
            (
                (merged["revisit"] - merged["revisit_expected"])
                .abs()
                .fillna(pd.Timedelta(0))
                < timedelta(seconds=1)
            ).all()
        )
        # every cell is reported
        self.assertEqual(len(result.cells.features), len(cells))
        expected_cells = grid_observations(expected, cells)
        self.assertEqual(
            sorted(f.properties["samples"] for f in result.cells.features),
            sorted(expected_cells["samples"].tolist()),
        )
        # timeline has one event per aggregated observation
        self.assertEqual(len(result.timeline.targets), len(points))
        self.assertEqual(
            sorted(result.timeline.members), sorted(m.name for m in members)
        )
        self.assertEqual(len(result.timeline.start), int(expected["samples"].sum()))
        self.assertTrue(all(s >= 0 for s in result.timeline.start))
        # cells map to points
        self.assertTrue(len(result.cell_targets) > 0)
        # sampling sufficiency is not assessed unless requested
        self.assertNotIn("relative_error", result.points.features[0].properties)
        self.assertNotIn("relative_error", result.cells.features[0].properties)
        self.assertIsNone(result.summary.sufficiency)
        self.assertIsNone(result.summary.event_response)
        # tracks for each member, colored by constellation
        self.assertEqual(len(result.tracks.tracks), len(members))
        self.assertTrue(all(c == "#ff0000" for c in result.colors.values()))
        # czml document
        czml = self.get_json(f"/analyze/coverage/{self.task_id}/czml")
        self.assertEqual(czml[0]["id"], "document")
        self.assertEqual(
            {p["id"] for p in czml[1:]},
            {f"sat/{m.name}" for m in members} | {f"fp/{m.name}/0" for m in members},
        )

    def test_analyze_coverage_across_antimeridian(self):
        satellite = Satellite(
            name="Sat",
            orbit=TwoLineElements(tle=TLE),
            instruments=[Instrument(name="I", field_of_regard=120)],
        )
        start = datetime(2022, 6, 21, tzinfo=timezone.utc)

        def analyze(mask):
            polygon = {"type": "Polygon", "coordinates": [list(mask.exterior.coords)]}
            result = self.analysis_result(
                "/analyze/coverage",
                CoverageAnalysisRequest(
                    satellites=[satellite],
                    start=start,
                    end=start + timedelta(days=1),
                    points=PointGenerator(distance=500e3, mask=polygon),
                    cells=CellGenerator(distance=500e3, mask=polygon),
                ),
                CoverageAnalysisResult,
            )
            # every point is in a cell
            indices = {i for cell in result.cell_targets.values() for i in cell}
            self.assertEqual(indices, set(range(len(result.points.features))))
            return {
                (
                    round((f.geometry.coordinates[0] + 180) % 360, 6),
                    round(f.geometry.coordinates[1], 6),
                ): f.properties["samples"]
                for f in result.points.features
            }

        samples = analyze(box(170, -10, 190, 10))
        self.assertGreater(sum(samples.values()), 0)
        # as on each side of the antimeridian
        self.assertEqual(
            samples,
            analyze(box(170, -10, 180, 10)) | analyze(box(-180, -10, -170, 10)),
        )

    def test_result_as_stored(self):
        # results are returned as tasks store them: as the endpoint's model
        # would serialize them (by alias, without `None`), or as MessagePack
        request = CoverageAnalysisRequest(
            satellites=[self.satellite],
            start=self.start,
            end=self.end,
            points=PointGenerator(method="equally_spaced", distance=5000e3),
            cells=CellGenerator(method="equally_spaced", distance=5000e3),
        )
        result = self.analysis_result("/analyze/coverage", request)
        response = self.client.get(f"/analyze/coverage/{self.task_id}")
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(
            response.text,
            CoverageAnalysisResult.model_validate(result).model_dump_json(
                by_alias=True, exclude_none=True
            ),
        )
        packed = self.client.get(
            f"/analyze/coverage/{self.task_id}",
            headers={"Accept": "application/x-msgpack"},
        )
        self.assertEqual(packed.headers["content-type"], "application/x-msgpack")
        self.assertEqual(msgpack.unpackb(packed.content), result)

    def test_analyze_coverage_sufficiency(self):
        result = self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(
                satellites=[self.satellite],
                start=self.start,
                end=self.end,
                points=PointGenerator(method="equally_spaced", distance=5000e3),
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
                sufficiency=SufficiencyOptions(
                    decorrelation_time=timedelta(hours=3),
                    standard_deviation=2.0,
                    target_relative_error=0.3,
                    local_time_bins=6,
                ),
            ),
            CoverageAnalysisResult,
        )
        points = generate_points_uniform_spacing(5000e3)
        observations = aggregate_observations(
            collect_observations(
                points,
                self.satellite.generate_members(),
                self.start,
                self.end,
                instrument_index=None,
            )
        )
        expected = estimate_sampling_error(
            observations,
            self.start,
            self.end,
            timedelta(hours=3),
            2.0,
            targets=points.geometry,
        )
        actual = from_geojson(
            result.points.model_dump_json(),
            timedeltas=["revisit_p50", "revisit_p90", "max_gap"],
        )
        merged = actual.merge(
            expected.drop(columns="geometry"),
            on="target_hash",
            suffixes=("", "_expected"),
        )
        self.assertEqual(len(merged), len(points))
        np.testing.assert_allclose(
            merged["relative_error"].to_numpy(dtype=float),
            merged["relative_error_expected"].to_numpy(dtype=float),
            equal_nan=True,
        )
        np.testing.assert_allclose(
            merged["sampling_error"].to_numpy(dtype=float),
            2 * merged["relative_error"].to_numpy(dtype=float),
            equal_nan=True,
        )
        # every point has a longest gap within the period
        self.assertTrue((actual["max_gap"] <= self.end - self.start).all())
        self.assertTrue(actual["local_time_coverage"].between(0, 1).all())
        # cells have the sufficiency of their points
        properties = result.cells.features[0].properties
        for column in (
            "relative_error",
            "sampling_error",
            "effective_samples",
            "max_gap",
            "local_time_coverage",
        ):
            self.assertIn(column, properties)
        # the summary
        summary = result.summary.sufficiency
        self.assertEqual(summary.decorrelation_time, 3 * 3600)
        self.assertEqual(summary.standard_deviation, 2.0)
        self.assertEqual(len(summary.local_time_shares), 6)
        self.assertAlmostEqual(sum(summary.local_time_shares), 1)
        self.assertEqual(
            summary.relative_error.count, int(actual["relative_error"].notna().sum())
        )
        self.assertGreaterEqual(summary.sufficient, 0)
        self.assertLessEqual(summary.sufficient, result.summary.observed)

    def test_analyze_coverage_invalid_sufficiency(self):
        for sufficiency in (
            {"decorrelationTime": 0},
            {"decorrelation_time": -60},
            {"decorrelationTime": 3600, "localTimeBins": 0},
            {"decorrelationTime": 3600, "standardDeviation": 0},
        ):
            response = self.client.post(
                "/analyze/coverage",
                json={
                    "satellites": [self.satellite.model_dump(mode="json")],
                    "start": "2022-06-01T00:00:00Z",
                    "end": "2022-06-02T00:00:00Z",
                    "points": {"method": "equally_spaced", "distance": 5000e3},
                    "cells": {"method": "equally_spaced", "distance": 5000e3},
                    "sufficiency": sufficiency,
                },
            )
            self.assertEqual(response.status_code, 422, sufficiency)

    def test_analyze_coverage_event_response(self):
        result = self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(
                satellites=[self.satellite],
                start=self.start,
                end=self.end,
                points=PointGenerator(method="equally_spaced", distance=5000e3),
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
                event_response=EventResponseOptions(deadline=timedelta(hours=3)),
            ),
            CoverageAnalysisResult,
        )
        for feature in result.points.features + result.cells.features:
            for column in (
                "responded",
                "response",
                "max_response",
                "within_deadline",
            ):
                self.assertIn(column, feature.properties)
        for feature in result.points.features:
            p = feature.properties
            self.assertEqual(p["samples"] > 0, p["responded"] > 0)
            self.assertLessEqual(p["within_deadline"], p["responded"] + 1e-9)
            if p["samples"] > 0:
                self.assertLessEqual(p["response_p50"], p["response_p90"])
                self.assertLessEqual(p["response_p90"], p["max_response"])
        summary = result.summary.event_response
        self.assertEqual(summary.deadline, 3 * 3600)
        self.assertGreater(summary.within_deadline, 0)
        self.assertLessEqual(summary.within_deadline, summary.responded)
        self.assertLessEqual(summary.responded, result.summary.observed)

    def test_analyze_coverage_geostationary_event_response(self):
        # events in constant view are answered at once
        result = self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(
                satellites=[
                    Satellite(
                        name="Geo",
                        orbit=GeosynchronousOrbit(longitude=-75, epoch=self.start),
                        instruments=[Instrument(name="Test", field_of_regard=17)],
                    )
                ],
                start=self.start,
                end=self.end,
                points=[Point(id=0, latitude=20, longitude=-80)],
                cells=CellGenerator(method="equally_spaced", distance=5000e3),
                event_response=EventResponseOptions(),
            ),
            CoverageAnalysisResult,
        )
        p = result.points.features[0].properties
        self.assertAlmostEqual(p["responded"], 1)
        self.assertAlmostEqual(p["max_response"], 0)
        self.assertNotIn("within_deadline", p)
        self.assertIsNone(result.summary.event_response.within_deadline)

    def test_analyze_coverage_invalid_deadline(self):
        for deadline in (0, -60, "soon"):
            response = self.client.post(
                "/analyze/coverage",
                json={
                    "satellites": [self.satellite.model_dump(mode="json")],
                    "start": "2022-06-01T00:00:00Z",
                    "end": "2022-06-02T00:00:00Z",
                    "points": {"method": "equally_spaced", "distance": 5000e3},
                    "cells": {"method": "equally_spaced", "distance": 5000e3},
                    "eventResponse": {"deadline": deadline},
                },
            )
            self.assertEqual(response.status_code, 422, deadline)

    def test_analyze_coverage_points_list(self):
        points = [
            Point(id=0, latitude=0, longitude=0),
            Point(id=1, latitude=40, longitude=-100),
        ]
        result = self.analysis_result(
            "/analyze/coverage",
            CoverageAnalysisRequest(
                satellites=[self.satellite],
                start=self.start,
                end=self.end,
                points=points,
                cells=[
                    {
                        "type": "Polygon",
                        "coordinates": [
                            [[-10, -10], [10, -10], [10, 10], [-10, 10], [-10, -10]]
                        ],
                    }
                ],
            ),
            CoverageAnalysisResult,
        )
        self.assertEqual(len(result.points.features), 2)
        self.assertEqual(len(result.cells.features), 1)
        self.assertEqual(list(result.cell_targets.values()), [[0]])

    def test_analyze_coverage_attitude(self):
        # the attitude of the satellite rotates the views of its pointed
        # instruments, not the field of regard of a simple one
        pointed = {
            "type": "pointed",
            "name": "P",
            "cross_track_field_of_view": 20,
            "along_track_field_of_view": 5,
        }
        simple = {"type": "instrument", "name": "S", "field_of_regard": 60}
        attitudes = {
            "none": None,
            "roll": {"type": "attitude", "roll_angle": 20},
            "target": {
                "type": "target",
                "targets": [{"latitude": 30, "longitude": -110}],
                "max_off_nadir_angle": 60,
            },
            "glint": {"type": "glint"},
        }

        def analyze(instrument, attitude):
            request = {
                "satellites": [
                    {
                        "name": "Sat",
                        "orbit": {
                            "type": "circular",
                            "mean_altitude": 500e3,
                            "inclination": 60,
                            # (over the day side)
                            "right_ascension_ascending_node": 280,
                            "epoch": "2022-01-01T00:00:00Z",
                        },
                        "instruments": [instrument],
                        "attitude": attitude,
                    }
                ],
                "start": "2022-01-01T00:00:00Z",
                "end": "2022-01-01T12:00:00Z",
                # (among them the target)
                "points": [
                    {"latitude": latitude, "longitude": longitude}
                    for latitude in range(-50, 60, 10)
                    for longitude in range(-180, 180, 10)
                ],
                "cells": [],
            }
            result = self.analysis_result("/analyze/coverage", json.dumps(request))
            self.get_json(f"/analyze/coverage/{self.task_id}/czml")
            features = result["points"]["features"]
            return [f["properties"]["samples"] for f in features]

        views = {name: analyze(pointed, a) for name, a in attitudes.items()}
        for name in ("roll", "target", "glint"):
            self.assertNotEqual(views[name], views["none"], name)
        self.assertEqual(analyze(simple, attitudes["roll"]), analyze(simple, None))
