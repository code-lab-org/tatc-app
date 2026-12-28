from datetime import datetime, timedelta, timezone

import pandas as pd
import shapely
from shapely.geometry import box, shape
from tatc.analysis import collect_footprints
from tatc.schemas import (
    Attitude,
    CircularOrbit,
    ConicalInstrument,
    Instrument,
    PointedInstrument,
    Satellite,
    WalkerConstellation,
)

from tatc_app.swaths.footprints import collect_step_footprints
from tatc_app.swaths.schemas import SwathAnalysisRequest, SwathAnalysisResult

from .base import TatcTestCase

PLATFORM = ["satellite", "instrument"]
CONICAL = ConicalInstrument(
    name="Conical", cone_angle=45, along_track_field_of_view=1, scan_half_width=70
)


def merge(footprints) -> shapely.Geometry:
    """
    Merges the valid footprints.
    """
    return shapely.union_all(
        shapely.force_2d(footprints[footprints.valid_obs].geometry.to_numpy())
    )


def sample_times(start: datetime, step: float, duration: float) -> pd.DatetimeIndex:
    """
    Gets the middle of each time step (seconds) of a duration (seconds).
    """
    return pd.DatetimeIndex(
        [
            start + timedelta(seconds=step * (i + 0.5))
            for i in range(int(duration / step))
        ]
    )


class AnalyzeSwathsTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.constellation = WalkerConstellation(
            name="W",
            orbit=CircularOrbit(altitude=700e3, inclination=98),
            instruments=[
                PointedInstrument(
                    name="Imager",
                    cross_track_field_of_view=40,
                    along_track_field_of_view=2,
                ),
                Instrument(name="Wide", field_of_regard=100),
            ],
            number_satellites=2,
            number_planes=2,
        )
        self.start = datetime(2022, 6, 1, tzinfo=timezone.utc)
        self.end = self.start + timedelta(hours=3)

    def test_swept_swaths_have_no_gaps(self):
        areas = {}
        for name, options in {
            "instant": {"along_track_field_of_view": 1},
            "swept": {"along_track_field_of_view": 1, "is_swept": True},
        }.items():
            constellation = self.constellation.model_copy(
                update={
                    "instruments": [
                        PointedInstrument(
                            name="Imager", cross_track_field_of_view=30, **options
                        )
                    ]
                }
            )
            result = self.analysis_result(
                "/analyze/swaths",
                SwathAnalysisRequest(
                    satellites=[constellation],
                    start=self.start,
                    # (within the first pass from the equator to near the pole)
                    end=self.start + timedelta(minutes=10),
                    step=timedelta(seconds=60),
                    segment=timedelta(minutes=10),
                ),
                SwathAnalysisResult,
            )
            swaths = [
                shape(feature.geometry.model_dump())
                for feature in result.swaths.features
            ]
            self.assertEqual(len(swaths), 2)
            areas[name] = swaths
        for instant, swept in zip(areas["instant"], areas["swept"]):
            # a view at an instant every step leaves most of the swath out
            self.assertEqual(len(instant.geoms), 11)
            self.assertLess(instant.area, 0.1 * swept.area)
            # one strip (in parts only if split at the antimeridian)
            self.assertLessEqual(len(getattr(swept, "geoms", [swept])), 2)

    def test_conical_footprints_cover_steps(self):
        # as those of the library do, if sampled so often that they overlap
        orbit = CircularOrbit(mean_altitude=500e3, inclination=60, epoch=self.start)
        aft = CONICAL.model_copy(
            update={"scan_center_azimuth": 120, "scan_half_width": 40}
        )
        attitude = Attitude(roll_angle=15, pitch_angle=5)
        region = box(-180, 10, 180, 30)
        for options, mask in (
            ({"instruments": [CONICAL]}, None),
            ({"instruments": [aft]}, None),
            ({"instruments": [CONICAL], "attitude": attitude}, None),
            ({"instruments": [CONICAL]}, region),
        ):
            satellite = Satellite(name="S", orbit=orbit, **options)
            expected = merge(
                collect_footprints(
                    [satellite], list(sample_times(self.start, 1, 1200)), mask=mask
                )
            )
            self.assertGreater(expected.area, 0)
            for step in (10, 60, 600):
                times = sample_times(self.start, step, 1200)
                with self.subTest(options=options, mask=mask, step=step):
                    footprints = collect_step_footprints(
                        [satellite], times, timedelta(seconds=step), None, mask
                    )
                    # (one for each time that observes the region)
                    self.assertFalse(footprints.time.duplicated().any())
                    self.assertTrue(footprints.time.isin(times).all())
                    if mask is None:
                        self.assertEqual(len(footprints), len(times))
                    difference = expected.symmetric_difference(merge(footprints))
                    self.assertLess(difference.area, 0.01 * expected.area)

    def test_footprints_of_mixed_instruments(self):
        pointed, simple = self.constellation.instruments
        orbit = self.constellation.orbit
        members = [
            Satellite(name="A", orbit=orbit, instruments=[pointed, CONICAL]),
            Satellite(name="B", orbit=orbit, instruments=[CONICAL, simple]),
        ]
        times = sample_times(self.start, 60, 300)

        def names(index):
            footprints = collect_step_footprints(
                members, times, timedelta(seconds=60), index
            )
            self.assertTrue(footprints.time.is_monotonic_increasing)
            self.assertEqual(
                len(footprints), len(times) * len(footprints.groupby(PLATFORM))
            )
            return sorted(footprints.groupby(PLATFORM).groups)

        self.assertEqual(names(0), [("A", "Imager"), ("B", "Conical")])
        self.assertEqual(names(1), [("A", "Conical"), ("B", "Wide")])
        self.assertEqual(
            names(None),
            [("A", "Conical"), ("A", "Imager"), ("B", "Conical"), ("B", "Wide")],
        )

    def test_analyze_conical_swaths(self):
        # over a region, with the swaths that satellites observe in common
        constellation = self.constellation.model_copy(
            update={"instruments": [CONICAL], "number_planes": 1}
        )
        region = box(-180, -30, 180, 30)
        result = self.analysis_result(
            "/analyze/swaths",
            SwathAnalysisRequest(
                satellites=[constellation],
                start=self.start,
                end=self.end,
                step=timedelta(seconds=60),
                segment=timedelta(minutes=30),
                region={
                    "type": "Polygon",
                    "coordinates": [list(region.exterior.coords)],
                },
                coincidence={"max_time_difference": timedelta(hours=2)},
            ),
            SwathAnalysisResult,
        )
        members = constellation.generate_members()
        observed = merge(
            collect_footprints(
                members,
                list(sample_times(self.start, 1.5, 3 * 3600)),
                mask=region,
            )
        )
        # (a share of the area, near that in degrees at low latitudes)
        share = observed.area / region.area
        self.assertGreater(share, 0.1)
        self.assertAlmostEqual(result.summary.covered, share, delta=0.05 * share)
        self.assertGreater(result.summary.coincidence.pairs, 0)

    def test_analyze_swaths(self):
        result = self.analysis_result(
            "/analyze/swaths",
            SwathAnalysisRequest(
                satellites=[self.constellation],
                start=self.start,
                end=self.end,
                step=timedelta(seconds=60),
                segment=timedelta(minutes=30),
            ),
            SwathAnalysisResult,
        )
        members = [m.name for m in self.constellation.generate_members()]
        self.assertEqual([t.name for t in result.tracks.tracks], members)
        for track in result.tracks.tracks:
            # 3 hours at 60 second steps (inclusive)
            self.assertEqual(len(track.positions), 4 * 181)
            # swath widths of each instrument
            self.assertEqual(
                [instrument.name for instrument in track.instruments],
                ["Imager", "Wide"],
            )
            for instrument in track.instruments:
                self.assertEqual(len(instrument.swath_widths), 2 * 181)
            # footprints computed by TAT-C for the pointed instrument, while
            # the simple instrument's footprint is its swath width's circle
            footprints = track.instruments[0].footprints
            self.assertEqual(len(footprints), 181)
            self.assertTrue(all(len(polygons) > 0 for _, polygons in footprints))
            self.assertIsNone(track.instruments[1].footprints)
            self.assertNotEqual(
                track.instruments[1].swath_widths[1],
                track.instruments[0].swath_widths[1],
            )
        self.assertEqual(result.systems, {member: 0 for member in members})
        # one segment per 30 minutes per member (for the pointed instrument)
        self.assertEqual(len(result.swaths.features), 2 * 6)
        for feature in result.swaths.features:
            self.assertEqual(feature.properties["instrument"], "Imager")
            self.assertLess(feature.properties["start"], feature.properties["end"])
        czml = self.get_json(f"/analyze/swaths/{self.task_id}/czml")
        self.assertEqual(czml[0]["id"], "document")
        ids = [packet["id"] for packet in czml]
        self.assertIn(f"sat/{members[0]}", ids)
        self.assertIn(f"fp/{members[0]}/0", ids)
        self.assertIn(f"fp/{members[0]}/0/0", ids)
        self.assertIn(f"fp/{members[0]}/1", ids)
        polygon = next(p for p in czml if p["id"] == f"fp/{members[0]}/0/0")
        self.assertEqual(polygon["parent"], f"fp/{members[0]}/0")
        self.assertGreater(len(polygon["polygon"]["positions"]), 1)
        circle = next(p for p in czml if p["id"] == f"fp/{members[0]}/1")
        self.assertIn("ellipse", circle)
        swaths = [packet for packet in czml if packet["id"].startswith("swath/")]
        self.assertGreaterEqual(len(swaths), 12)
        self.assertTrue(all(p["availability"].endswith("Z") for p in swaths))

    def test_instrument_colors(self):
        request = SwathAnalysisRequest.model_validate(
            {
                "satellites": [self.constellation.model_dump(mode="json")],
                "instrumentColors": [[None, "#00ff00"]],
                "start": self.start,
                "end": self.end,
                "segment": None,
            }
        )
        members = [m.name for m in self.constellation.generate_members()]
        self.assertEqual(
            request.get_member_instrument_colors(),
            {member: [None, "#00ff00"] for member in members},
        )
        # only default colors, or none
        for colors in ([[None, None]], [None], None):
            request.instrument_colors = colors
            self.assertEqual(request.get_member_instrument_colors(), {})
        # colors must be `#rrggbb`
        with self.assertRaises(ValueError):
            SwathAnalysisRequest(
                satellites=[self.constellation],
                instrument_colors=[["green"]],
                start=self.start,
                end=self.end,
            )
        with self.assertRaises(ValueError):
            SwathAnalysisRequest(
                satellites=[self.constellation],
                colors=["green"],
                start=self.start,
                end=self.end,
            )
        # tracks carry the chosen colors of instruments
        request.instrument_colors = [[None, "#00ff00"]]
        result = self.analysis_result("/analyze/swaths", request, SwathAnalysisResult)
        for track in result.tracks.tracks:
            self.assertEqual(
                [instrument.color for instrument in track.instruments],
                [None, "#00ff00"],
            )
        czml = self.get_json(f"/analyze/swaths/{self.task_id}/czml")
        circle = next(p for p in czml if p["id"] == f"fp/{members[0]}/1")
        self.assertEqual(
            circle["ellipse"]["material"]["solidColor"]["color"]["rgba"][:3],
            [0, 255, 0],
        )

    def test_analyze_tracks_only(self):
        result = self.analysis_result(
            "/analyze/swaths",
            SwathAnalysisRequest(
                satellites=[self.constellation],
                start=self.start,
                end=self.end,
                segment=None,
            ),
            SwathAnalysisResult,
        )
        self.assertEqual(len(result.tracks.tracks), 2)
        self.assertEqual(len(result.swaths.features), 0)

    def test_exclude_members(self):
        members = [m.name for m in self.constellation.generate_members()]
        request = SwathAnalysisRequest.model_validate(
            {
                "satellites": [self.constellation.model_dump(mode="json")],
                "excludeMembers": [members[0], "unknown"],
                "start": self.start,
                "end": self.end,
                "segment": None,
            }
        )
        self.assertEqual([m.name for m in request.get_members()], members[1:])
        result = self.analysis_result("/analyze/swaths", request, SwathAnalysisResult)
        self.assertEqual([t.name for t in result.tracks.tracks], members[1:])
        # all members excluded
        response = self.client.post(
            "/analyze/swaths",
            json={
                "satellites": [self.constellation.model_dump(mode="json")],
                "excludeMembers": members,
                "start": "2022-06-01T00:00:00Z",
                "end": "2022-06-01T03:00:00Z",
                "segment": None,
            },
        )
        self.assertEqual(response.status_code, 422)
        # members of distinct constellations must have distinct names
        response = self.client.post(
            "/analyze/swaths",
            json={
                "satellites": [self.constellation.model_dump(mode="json")] * 2,
                "start": "2022-06-01T00:00:00Z",
                "end": "2022-06-01T03:00:00Z",
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("Duplicate satellite name", response.text)

    def test_too_many_steps(self):
        response = self.client.post(
            "/analyze/swaths",
            json={
                "satellites": [self.constellation.model_dump(mode="json")],
                "start": "2022-01-01T00:00:00Z",
                "end": "2023-01-01T00:00:00Z",
                "step": "PT1S",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_display(self):
        # the animation (and swath segments) span the first hour
        display_end = self.start + timedelta(hours=1)
        request = SwathAnalysisRequest(
            satellites=[self.constellation],
            start=self.start,
            end=self.end,
            display={"start": self.start, "end": display_end, "delta": 120},
            step=timedelta(seconds=60),
            segment=timedelta(minutes=30),
        )
        self.assertEqual(request.get_display_end(), display_end)
        # without a region, footprints are sampled only over the animation
        self.assertEqual(request.get_sample_times()[-1], display_end)
        result = self.analysis_result("/analyze/swaths", request, SwathAnalysisResult)
        for track in result.tracks.tracks:
            # 1 hour at 120 second steps (inclusive)
            self.assertEqual(len(track.positions), 4 * 31)
        # two segments per member over the hour
        self.assertEqual(len(result.swaths.features), 2 * 2)
        for feature in result.swaths.features:
            self.assertLessEqual(
                datetime.fromisoformat(feature.properties["end"]), display_end
            )
        self.assertIsNone(result.summary)
        self.assertIsNone(result.region)
        self.assertEqual(result.observations, [])

    def test_saved_run_without_region(self):
        request = SwathAnalysisRequest(
            satellites=[self.constellation],
            start=self.start,
            end=self.start + timedelta(hours=1),
        )
        task = self.run_analysis("/analyze/swaths", request)
        response = self.client.post(
            "/runs",
            json={
                "name": "Swaths",
                "analysis": "swaths",
                "taskId": task["task_id"],
                "request": request.model_dump(mode="json"),
                "design": {
                    "version": 2,
                    "satellites": [],
                    "stations": [],
                    "targets": [],
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["summary"])
