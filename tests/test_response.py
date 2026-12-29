from datetime import datetime, timedelta, timezone

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point as GeoPoint
from shapely.geometry import box
from tatc.analysis import compute_response_statistics
from tatc.utils.geometry import hash_geometry

from tatc_app.analysis.metrics import Weighting
from tatc_app.analysis.response import (
    DURATION_COLUMNS,
    compute_delivery_response,
    compute_observation_response,
    grid_response,
)
from tatc_app.analysis.summary import summarize_response

from .base import TatcTestCase

START = datetime(2022, 6, 1, tzinfo=timezone.utc)
END = datetime(2022, 6, 2, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
DAY = 86400


def points_frame(count: int) -> gpd.GeoDataFrame:
    """
    Creates points along the equator (identified by their hash).
    """
    geometries = [GeoPoint(10 * i, 0) for i in range(count)]
    return gpd.GeoDataFrame(
        {"target_hash": [hash_geometry(g) for g in geometries]},
        geometry=geometries,
        crs="EPSG:4326",
    )


def observations_frame(points: gpd.GeoDataFrame, periods: dict) -> gpd.GeoDataFrame:
    """
    Creates observations of points (by index) over periods (hours after the
    start).
    """
    return gpd.GeoDataFrame(
        [
            {
                "target_hash": points["target_hash"][index],
                "start": START + start * HOUR,
                "epoch": START + (start + end) / 2 * HOUR,
                "end": START + end * HOUR,
                "geometry": points.geometry[index],
            }
            for index, pairs in periods.items()
            for start, end in pairs
        ],
        columns=["target_hash", "start", "epoch", "end", "geometry"],
        geometry="geometry",
        crs="EPSG:4326",
    )


def hours(values: pd.Series) -> np.ndarray:
    return (values / pd.Timedelta(HOUR)).to_numpy(dtype=float)


class ObservationResponseTestCase(TatcTestCase):
    def test_known_waits(self):
        # p0 is observed 6-8 h and 12-18 h, p1 always, and p2 never
        points = points_frame(3)
        observations = observations_frame(points, {0: [(12, 18), (6, 8)], 1: [(0, 24)]})
        result = compute_observation_response(
            observations, points, START, END, deadline=HOUR
        )
        self.assertEqual(result["target_hash"].tolist(), points["target_hash"].tolist())
        # events after 18 h are not answered
        np.testing.assert_allclose(result["responded"], [18 / 24, 1, 0])
        # gaps of 6 and 4 h, and none waits during the 8 h of observations
        np.testing.assert_allclose(
            hours(result["response"]), [(36 + 16) / 2 / 18, 0, np.nan]
        )
        np.testing.assert_allclose(hours(result["max_response"]), [6, 0, np.nan])
        # half (9 h) wait at most 0.5 h: 8 h of observations, and 2 of 0.5 h
        np.testing.assert_allclose(hours(result["response_p50"]), [0.5, 0, np.nan])
        np.testing.assert_allclose(hours(result["response_p90"]), [4.2, 0, np.nan])
        np.testing.assert_allclose(result["within_deadline"], [10 / 24, 1, 0])

    def test_instants_match_library(self):
        # observations at instants have the waits of the library
        rng = np.random.default_rng(1)
        points = points_frame(20)
        observations = observations_frame(
            points,
            {
                i: [(t, t) for t in rng.uniform(0, 24, rng.integers(1, 12))]
                for i in range(19)
            },
        )
        deadline = 2 * HOUR
        actual = compute_observation_response(
            observations, points, START, END, deadline
        )
        expected = compute_response_statistics(
            observations, START, END, deadline=deadline, targets=points
        ).rename(columns=lambda c: c.replace("response p", "response_p"))
        merged = points[["target_hash"]].merge(expected, on="target_hash", how="left")
        for column in ("responded", "within_deadline"):
            np.testing.assert_allclose(actual[column], merged[column], atol=1e-9)
        for column in DURATION_COLUMNS:
            np.testing.assert_allclose(
                hours(actual[column]), hours(merged[column]), atol=1e-6
            )

    def test_overlapping_periods_match_sampled_events(self):
        # (including periods that overlap, contain others, and pass the ends)
        rng = np.random.default_rng(2)
        points = points_frame(10)
        periods = {
            i: [
                (t, t + d) for t, d in zip(rng.uniform(-1, 24, 8), rng.uniform(0, 3, 8))
            ]
            for i in range(10)
        }
        result = compute_observation_response(
            observations_frame(points, periods), points, START, END, HOUR
        )
        onsets = (np.arange(48000) + 0.5) * 24 / 48000
        for i, pairs in periods.items():
            waits = np.min(
                [
                    np.where(onsets <= min(e, 24), np.maximum(s - onsets, 0), np.inf)
                    for s, e in pairs
                    if s <= 24
                ],
                axis=0,
            )
            answered = waits[np.isfinite(waits)]
            row = result.iloc[i]
            self.assertAlmostEqual(row["responded"], len(answered) / 48000, 3)
            self.assertAlmostEqual(row["within_deadline"], np.mean(waits <= 1), 3)
            for column, value in {
                "response": answered.mean(),
                "response_p50": np.quantile(answered, 0.5),
                "response_p90": np.quantile(answered, 0.9),
                "max_response": answered.max(),
            }.items():
                self.assertAlmostEqual(row[column] / HOUR, value, 2, (i, column))

    def test_no_observations(self):
        points = points_frame(2)
        for observations in (
            observations_frame(points, {}),
            # only at the start: no event precedes it
            observations_frame(points, {0: [(0, 0)]}),
        ):
            result = compute_observation_response(observations, points, START, END)
            self.assertEqual(result["responded"].tolist(), [0, 0])
            self.assertTrue(result["response"].isna().all())
            self.assertNotIn("within_deadline", result.columns)
            summary = summarize_response(result, Weighting.uniform)
            self.assertEqual(summary.responded, 0)
            self.assertIsNone(summary.response)
            self.assertIsNone(summary.within_deadline)


class DeliveryResponseTestCase(TatcTestCase):
    def test_earliest_delivery(self):
        # observations at 6 h (delivered at 20 h) and 12 h (delivered at 14 h),
        # and at 18 h (never delivered)
        points = points_frame(2)
        latencies = pd.DataFrame(
            {
                "target_hash": points["target_hash"][0],
                "observed": [START + h * HOUR for h in (6, 12, 18)],
                "downlinked": [START + 20 * HOUR, START + 14 * HOUR, pd.NaT],
            }
        )
        result = compute_delivery_response(latencies, points, START, END, 4 * HOUR)
        # events until 12 h are answered at 14 h
        np.testing.assert_allclose(result["responded"], [0.5, 0])
        np.testing.assert_allclose(hours(result["response"]), [8, np.nan])
        np.testing.assert_allclose(hours(result["response_p50"]), [8, np.nan])
        np.testing.assert_allclose(hours(result["max_response"]), [14, np.nan])
        np.testing.assert_allclose(result["within_deadline"], [2 / 24, 0])


class GridSummaryTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.points = points_frame(3)
        self.result = compute_observation_response(
            observations_frame(self.points, {0: [(12, 12)], 1: [(24, 24)]}),
            self.points,
            START,
            END,
            6 * HOUR,
        )

    def test_grid_response(self):
        cells = gpd.GeoDataFrame(
            {"cell_id": ["a", "b", "c"]},
            geometry=[box(0, 0, 1, 1)] * 3,
            crs="EPSG:4326",
        )
        gridded = grid_response(self.result, cells, {"a": [0, 1, 2], "b": [2]})
        # points without a response count only toward the shares
        np.testing.assert_allclose(gridded["responded"], [0.5, 0, np.nan])
        np.testing.assert_allclose(gridded["within_deadline"], [1 / 6, 0, np.nan])
        np.testing.assert_allclose(hours(gridded["response"]), [9, np.nan, np.nan])
        np.testing.assert_allclose(hours(gridded["max_response"]), [24, np.nan, np.nan])

    def test_summarize_response(self):
        summary = summarize_response(self.result, Weighting.uniform, 6 * HOUR)
        self.assertEqual(summary.deadline, DAY / 4)
        self.assertAlmostEqual(summary.responded, 0.5)
        self.assertAlmostEqual(summary.within_deadline, 1 / 6)
        self.assertEqual(summary.response.count, 2)
        self.assertAlmostEqual(summary.response.mean, 9 * 3600)
        self.assertAlmostEqual(summary.max_response.max, DAY)
        self.assertAlmostEqual(sum(summary.response_histogram.shares), 1)
