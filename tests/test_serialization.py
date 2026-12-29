import json
import unittest

import geopandas as gpd
import pandas as pd
from pandas.testing import assert_frame_equal
from shapely.geometry import Point, box

from tatc_app.utils.serialization import (
    empty_frame,
    from_geojson,
    pack_frame,
    to_geojson,
    unpack_frame,
)

DATETIMES = ["start", "end"]
TIMEDELTAS = ["access"]


class PackFrameTestCase(unittest.TestCase):
    """
    Data frames passed between tasks are the same as if passed as GeoJSON.
    """

    def setUp(self):
        start = pd.Timestamp("2026-01-01T00:00:00.123456789Z")
        steps = pd.to_timedelta([0, 0.0005, 0.0015, 86399.9996], unit="s")
        self.frame = gpd.GeoDataFrame(
            {
                "name": ["a", None, "\u0121", "d"],
                "count": [1, 2, 3, 4],
                "share": [0.1, None, 1 / 3, 2.0],
                "flag": [True, False, True, False],
                "nothing": pd.Series([None] * 4, dtype=object),
                "start": start + steps,
                "end": pd.Series(start + 7 * steps).where([True, False, True, True]),
                "access": pd.Series(steps).where([True, True, False, True]),
            },
            geometry=[
                Point(1 / 3, 2, 100),
                Point(1 / 3, 2, 100),
                box(0, 0, 1, 1),
                Point(3, 4),
            ],
            crs="EPSG:4326",
            index=[7, 3, 5, 1],
        )

    def test_same_as_geojson(self):
        for name, frame in (
            ("all", self.frame),
            ("one", self.frame.iloc[1:2]),
            ("none missing", self.frame.iloc[[0, 3]]),
        ):
            with self.subTest(name):
                expected = from_geojson(to_geojson(frame), DATETIMES, TIMEDELTAS)
                # (pandas infers the unit of times from their strings)
                for column in DATETIMES:
                    expected[column] = expected[column].dt.as_unit("us")
                actual = unpack_frame(pack_frame(frame))
                self.assertEqual(actual.crs, expected.crs)
                assert_frame_equal(actual[expected.columns], expected)

    def test_geometries_once(self):
        packed = json.loads(pack_frame(self.frame))
        self.assertEqual(packed["geometry"], [0, 0, 1, 2])
        self.assertEqual(len(packed["geometries"]), 3)

    def test_empty(self):
        columns = ["name", "start", "access", "geometry"]
        typed = empty_frame(columns, ["start"], ["access"])
        for frame in (empty_frame(columns), typed, self.frame.iloc[:0]):
            unpacked = unpack_frame(pack_frame(frame), typed)
            self.assertEqual(list(unpacked.columns), columns)
            self.assertEqual(unpacked.crs, typed.crs)
            # (of the types to compute with)
            self.assertEqual(len(unpacked["start"].dt.tz_convert("UTC")), 0)
            self.assertEqual(len(unpacked["access"].dt.total_seconds()), 0)
        self.assertEqual(list(unpack_frame(pack_frame(typed)).columns), columns)
