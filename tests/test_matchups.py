import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import ValidationError
from pyproj import Geod
from shapely.geometry import Point, box, shape
from tatc.analysis import collect_observations, collect_region_observations
from tatc.catalog import get_system
from tatc.schemas import (
    CircularOrbit,
    Instrument,
    LimbSounder,
    PointedInstrument,
    RadarStation,
    Satellite,
    WalkerConstellation,
)

from tatc_app import limits
from tatc_app.matchups.platforms import find_passed, resolve_platforms, sample_path
from tatc_app.matchups.router import _cut_path
from tatc_app.matchups.schemas import (
    Flight,
    MatchupAnalysisRequest,
    MatchupAnalysisResult,
    NetworkSelection,
    Site,
    Waypoint,
)
from tatc_app.matchups.tasks import (
    MATCHUP_COLUMNS,
    _match_passes,
    compute_area,
    merge_instruments,
)

from .base import TatcTestCase

GEOD = Geod(ellps="WGS84")
START = datetime(2026, 7, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
WIDE = Instrument(name="Wide", field_of_regard=100)
NARROW = Instrument(name="Narrow", field_of_regard=30)
WALKER = WalkerConstellation(
    name="Walker",
    orbit=CircularOrbit(mean_altitude=600e3, inclination=70, epoch=START),
    number_satellites=4,
    number_planes=2,
    instruments=[WIDE, NARROW],
)
SITES = [
    Site(name="Phoenix", latitude=33.4, longitude=-112),
    Site(name="Also Phoenix", latitude=33.4, longitude=-112),
    Site(name="Pole", latitude=89.9, longitude=0),
]
RADAR = RadarStation(name="Flagstaff", latitude=35.2, longitude=-111.6)
FLIGHT = Flight(
    name="Survey",
    waypoints=[
        Waypoint(latitude=34.6, longitude=-118.1),
        Waypoint(latitude=36.6, longitude=-97.5),
    ],
    start=START + 10 * HOUR,
    altitude=20000,
)
# a region about Oklahoma
OKLAHOMA = {
    "type": "Polygon",
    "coordinates": [[[-100, 34], [-94, 34], [-94, 37], [-100, 37], [-100, 34]]],
}


def matchup_request(**options) -> MatchupAnalysisRequest:
    options.setdefault("satellites", [WALKER])
    options.setdefault("start", START)
    options.setdefault("end", START + 24 * HOUR)
    return MatchupAnalysisRequest(**options)


class TestMatchupPlatforms(unittest.TestCase):
    def test_networks(self):
        platforms = resolve_platforms(
            matchup_request(
                networks=[
                    NetworkSelection(id="nexrad"),
                    NetworkSelection(id="asos"),
                    NetworkSelection(id="tao"),
                ],
                region=OKLAHOMA,
                sites=SITES[:1],
                radars=[RADAR],
            )
        )
        points = platforms.points
        # sites come first; a network without stations in the region is listed
        self.assertEqual(
            [tuple(group) for group in platforms.groups],
            [
                ("Automated Surface Observing System", "site"),
                ("Tropical Atmosphere Ocean array", "site"),
                ("Other sites", "site"),
                ("NEXRAD", "radar"),
                ("Other radars", "radar"),
            ],
        )
        self.assertTrue(points["kind"].is_monotonic_decreasing)  # site, radar
        region = shape(OKLAHOMA)
        listed = points[points["station"].notna()]
        self.assertTrue(listed.within(region).all())
        for system, kind in (("asos", "site"), ("nexrad", "radar")):
            expected = get_system(system).build(region=region)
            self.assertEqual(
                list(listed["station"][listed["kind"] == kind]),
                [station.name for station in expected],
            )
        # named by the network
        names = get_system("nexrad").get_member_names()
        radar = listed[listed["station"] == "KTLX"].iloc[0]
        self.assertEqual(radar["name"], names["KTLX"])
        self.assertEqual(points.iloc[-1]["name"], "Flagstaff")
        # the coverage of each radar
        self.assertEqual(
            list(platforms.coverage["platform"]),
            list(points.index[points["kind"] == "radar"]),
        )
        self.assertTrue(
            platforms.coverage.geometry.iloc[-1].equals(RADAR.compute_footprint(3000))
        )

    def test_region_across_the_antimeridian(self):
        ring = [[170, 50], [205, 50], [205, 60], [170, 60], [170, 50]]
        platforms = resolve_platforms(
            matchup_request(
                networks=[NetworkSelection(id="asos")],
                region={"type": "Polygon", "coordinates": [ring]},
            )
        )
        longitudes = platforms.points.geometry.x
        self.assertGreater(len(longitudes), 3)
        self.assertTrue(((longitudes >= 170) | (longitudes <= -155)).all())

    def test_members(self):
        request = matchup_request(
            networks=[NetworkSelection(id="asos", members=["PHX", "JFK"])]
        )
        self.assertEqual(
            list(resolve_platforms(request).points["station"]), ["PHX", "JFK"]
        )

    def test_path(self):
        path = sample_path(FLIGHT, START)
        self.assertEqual(path["time"].iloc[0], 10 * 3600)
        _, _, length = GEOD.inv(-118.1, 34.6, -97.5, 36.6)
        self.assertAlmostEqual(path["length"].sum() / length, 1, places=6)
        # at the ground speed (at the altitude of the aircraft)
        duration = path["time"].iloc[-1] - path["time"].iloc[0]
        self.assertAlmostEqual(
            duration, length * (1 + 20 / 6371) / FLIGHT.ground_speed, delta=2
        )

    def test_passed_sites(self):
        # sites at distances from the great circle between two samples
        path = sample_path(FLIGHT, START)
        a, b = path.iloc[400], path.iloc[401]
        azimuth, _, length = GEOD.inv(
            a["longitude"], a["latitude"], b["longitude"], b["latitude"]
        )
        x, y, _ = GEOD.fwd(a["longitude"], a["latitude"], azimuth, length / 2)
        places = [
            Point(GEOD.fwd(x, y, azimuth + side, distance)[:2])
            for side, distance in ((90, 4900), (-90, 4900), (90, 5100), (0, 9e6))
        ]
        points = pd.DataFrame({"geometry": places}, index=[3, 5, 7, 9])
        self.assertEqual(find_passed(path, points, 5000), [3, 5])
        self.assertEqual(find_passed(path, points.iloc[:0], 5000), [])


class TestMergeInstruments(unittest.TestCase):
    def test_merge(self):
        rows = [
            (0, "A", "x", 0, 100, 40, None),
            (0, "A", "y", 20, 60, 45, None),
            # (within the first, but after the second)
            (0, "A", "z", 80, 90, 30, None),
            (0, "A", "x", 500, 600, 20, None),
            (0, "B", "x", 50, 70, 10, None),
            (1, "A", "x", 50, 70, None, 0.5),
        ]
        merged = merge_instruments(pd.DataFrame(rows[::-1], columns=MATCHUP_COLUMNS))
        self.assertEqual(
            list(
                merged[
                    ["platform", "satellite", "instrument", "start", "end"]
                ].itertuples(index=False, name=None)
            ),
            [
                (0, "A", "x, y, z", 0, 100),
                (0, "A", "x", 500, 600),
                (0, "B", "x", 50, 70),
                (1, "A", "x", 50, 70),
            ],
        )
        self.assertEqual(merged["elevation"][0], 45)
        self.assertEqual(merged["share"][3], 0.5)

    def test_share_of_several_instruments(self):
        # of a square coverage at the equator: apart, overlapping, and on its own
        coverage = box(0, 0, 10, 10)
        rows = [
            (0, "A", "x", 0, 100, box(0, 0, 3, 10)),
            (0, "A", "y", 20, 60, box(7, 0, 10, 10)),
            (1, "A", "x", 0, 100, box(0, 0, 6, 10)),
            (1, "A", "y", 20, 60, box(4, 0, 8, 10)),
            (2, "A", "x", 0, 100, box(0, 0, 5, 10)),
        ]
        frame = pd.DataFrame(
            rows,
            columns=["platform", "satellite", "instrument", "start", "end", "observed"],
        )
        area = compute_area(gpd.GeoSeries([coverage]))[0]
        merged = merge_instruments(
            frame.assign(
                elevation=np.nan,
                area=area,
                share=compute_area(gpd.GeoSeries(frame["observed"])) / area,
            )
        )
        self.assertEqual(list(merged.columns), MATCHUP_COLUMNS)
        np.testing.assert_allclose(merged["share"], [0.6, 0.8, 0.5])

    def test_empty(self):
        merged = merge_instruments(pd.DataFrame(columns=MATCHUP_COLUMNS))
        self.assertEqual(list(merged.columns), MATCHUP_COLUMNS)


class TestMatchupAnalysis(TatcTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.request = matchup_request(
            sites=SITES, radars=[RADAR], flights=[FLIGHT], max_time_difference=2 * HOUR
        )
        case = cls()
        case.setUp()
        cls.result = case.analysis_result(
            "/analyze/matchups", cls.request, MatchupAnalysisResult
        )
        cls.czml = case.get_json(f"/analyze/matchups/{case.task_id}/czml")
        cls.members = WALKER.generate_members()

    def matchups_of(self, index: int) -> pd.DataFrame:
        timeline = self.result.timeline
        frame = pd.DataFrame(
            {
                "target": timeline.target,
                "satellite": [timeline.members[i] for i in timeline.member],
                "instrument": [timeline.instruments[i] for i in timeline.instrument],
                "start": timeline.start,
                "end": timeline.end,
                "elevation": timeline.elevation,
                "share": timeline.share,
            }
        )
        return frame[frame["target"] == index].reset_index(drop=True)

    def test_sites(self):
        # the narrow view is always within the wide view of a satellite
        expected = collect_observations(
            Point(-112, 33.4), self.members, START, START + 24 * HOUR
        ).sort_values("start")
        matchups = self.matchups_of(0)
        self.assertGreater(len(expected), 4)
        self.assertEqual(list(matchups["satellite"]), list(expected["satellite"]))
        for key in ("start", "end"):
            np.testing.assert_allclose(
                matchups[key],
                (expected[key] - pd.Timestamp(START)).dt.total_seconds(),
                atol=0.01,
            )
        self.assertIn("Wide", set(matchups["instrument"]))
        self.assertTrue(matchups["share"].isna().all())
        self.assertTrue((matchups["elevation"] > 20).all())
        # a site at the same place has the same matchups
        columns = ["satellite", "instrument", "start", "end", "elevation"]
        pd.testing.assert_frame_equal(
            matchups[columns], self.matchups_of(1)[columns], check_exact=True
        )
        # out of reach
        pole = self.result.points.features[2].properties
        self.assertEqual((pole["name"], pole["matchups"]), ("Pole", 0))
        phoenix = self.result.points.features[0].properties
        self.assertEqual(phoenix["matchups"], len(expected))
        self.assertAlmostEqual(
            phoenix["interval"], matchups["start"].diff().mean(), places=0
        )
        self.assertAlmostEqual(phoenix["first"], matchups["start"][0])

    def test_radars(self):
        footprint = RADAR.compute_footprint(3000)
        expected = collect_region_observations(
            [footprint], self.members, START, START + 24 * HOUR
        ).sort_values("start")
        matchups = self.matchups_of(3)
        self.assertEqual(list(matchups["satellite"]), list(expected["satellite"]))
        area = abs(GEOD.geometry_area_perimeter(footprint)[0])
        np.testing.assert_allclose(
            matchups["share"],
            [
                abs(GEOD.geometry_area_perimeter(swath)[0]) / area
                for swath in expected.geometry
            ],
            atol=0.01,
        )
        self.assertTrue(matchups["elevation"].isna().all())
        [cell] = self.result.cells.features
        self.assertEqual(self.result.cell_targets, {cell.properties["cell_id"]: [3]})
        self.assertAlmostEqual(
            cell.properties["share"], matchups["share"].mean(), places=3
        )
        self.assertEqual(cell.properties["matchups"], len(matchups))

    def test_radar_and_instruments_side_by_side(self):
        # instruments that view either side of the track, apart from each other
        sides = [
            PointedInstrument(
                name=name,
                field_of_regard=60,
                cross_track_field_of_view=16,
                along_track_field_of_view=5,
                roll_angle=roll,
            )
            for name, roll in (("Left", -15), ("Right", 15))
        ]
        satellite = Satellite(
            name="Sides", orbit=WALKER.orbit.model_copy(), instruments=sides
        )
        end = START + 72 * HOUR
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(satellites=[satellite], radars=[RADAR], end=end),
            MatchupAnalysisResult,
        ).timeline
        coverage = RADAR.compute_footprint(3000)
        observed = collect_region_observations(
            [coverage], satellite, START, end, instrument_index=None
        )
        both = [
            k for k, i in enumerate(result.instrument) if "," in result.instruments[i]
        ]
        self.assertGreater(len(both), 0)
        gains = []
        for k in both:
            first, last = (
                START + timedelta(seconds=time)
                for time in (result.start[k], result.end[k])
            )
            swaths = observed.geometry[
                (observed["start"] < last) & (observed["end"] > first)
            ]
            self.assertEqual(len(swaths), 2)
            share = compute_area(gpd.GeoSeries([swaths.union_all()]))[0]
            total = compute_area(gpd.GeoSeries([coverage]))[0]
            self.assertAlmostEqual(result.share[k], share / total, places=3)
            gains.append(result.share[k] - compute_area(swaths).max() / total)
        self.assertGreater(max(gains), 0.05)

    def test_flights(self):
        # each sample of the path, on its own
        path = sample_path(FLIGHT, START)
        observations = []
        for i in range(0, len(path), 50):
            sample = path.iloc[i]
            time = START + timedelta(seconds=sample["time"])
            observed = collect_observations(
                Point(sample["longitude"], sample["latitude"]),
                self.members,
                START,
                START + 24 * HOUR,
            )
            for row in observed.itertuples():
                gap = max(row.start - time, time - row.end, timedelta(0))
                if gap <= 2 * HOUR:
                    observations.append((i, row.satellite, row.start, row.end, gap))
        [flight] = self.result.flights
        self.assertGreater(len(flight.matchups), 1)

        def within(matchup, sample: int) -> bool:
            time = START + timedelta(seconds=path["time"][sample])
            return matchup.flight_start <= time <= matchup.flight_end

        margin = timedelta(seconds=1)
        found = set()
        for i, satellite, start, end, gap in observations:
            matches = [
                k
                for k, m in enumerate(flight.matchups)
                if m.satellite == satellite
                and m.start - margin <= start
                and end <= m.end + margin
                and within(m, i)
            ]
            self.assertEqual(len(matches), 1)
            self.assertLessEqual(
                flight.matchups[matches[0]].time_difference, gap.total_seconds() + 1
            )
            found.update(matches)
        self.assertGreater(len(found), 1)
        for matchup in flight.matchups:
            self.assertLessEqual(matchup.time_difference, 7200)
            self.assertLessEqual(matchup.length, flight.length + 1)
        self.assertLessEqual(flight.matched_length, flight.length)
        # it crosses the coverage of the radar, but passes no site
        self.assertEqual(flight.radars, [3])
        self.assertTrue(0 < flight.radar_length < 460e3)
        self.assertEqual(flight.sites, [])

    def test_summary(self):
        summary = self.result.summary
        self.assertEqual((summary.sites, summary.matched_sites), (3, 2))
        self.assertEqual((summary.radars, summary.matched_radars), (1, 1))
        self.assertEqual((summary.flights, summary.matched_flights), (1, 1))
        count = len(self.matchups_of(0))
        self.assertEqual(summary.site_matchups, 2 * count)
        self.assertAlmostEqual(summary.site_matchups_per_day, 2 * count / 3)
        self.assertEqual(
            sum(s.site_matchups for s in summary.satellites), summary.site_matchups
        )
        self.assertEqual(
            sum(s.radar_matchups for s in summary.satellites), summary.radar_matchups
        )
        self.assertEqual(
            sum(s.flight_matchups for s in summary.satellites),
            summary.flight_matchups,
        )
        self.assertEqual(
            [(g.name, g.platforms, g.matched) for g in summary.groups],
            [("Other sites", 3, 2), ("Other radars", 1, 1)],
        )

    def test_animation(self):
        ids = [packet["id"] for packet in self.czml]
        self.assertIn("flight/0/path", ids)
        aircraft = self.czml[ids.index("flight/0")]
        self.assertEqual(len(aircraft["position"]["cartographicDegrees"]) % 4, 0)
        matchups = [i for i in ids if i.startswith("flight/0/matchup")]
        self.assertGreater(len(matchups), 1)

    def test_parallel_lines(self):
        # a flight back and forth across a swath much narrower than its lines
        lines = [
            Waypoint(latitude=40 + 0.15 * i, longitude=x)
            for i in range(12)
            for x in ((-100, -92) if i % 2 else (-92, -100))
        ]
        flight = Flight(
            name="Lines", waypoints=lines, start=START + 6 * HOUR, ground_speed=300
        )
        narrow = Instrument(name="Narrow", field_of_regard=20)
        orbit = CircularOrbit(mean_altitude=600e3, inclination=98, epoch=START)
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(
                satellites=[
                    WalkerConstellation(
                        name="Walker",
                        orbit=orbit,
                        number_satellites=6,
                        number_planes=6,
                        instruments=[narrow],
                    )
                ],
                flights=[flight],
                max_time_difference=10 * HOUR,
            ),
            MatchupAnalysisResult,
        )
        [path] = result.flights
        self.assertGreater(max(len(m.parts) for m in path.matchups), 3)
        for matchup in path.matchups:
            ends = [time for part in matchup.parts for time in part]
            self.assertEqual(ends, sorted(ends))
            for time, end in (
                (matchup.flight_start, ends[0]),
                (matchup.flight_end, ends[-1]),
            ):
                self.assertAlmostEqual((time - START).total_seconds(), end, places=3)
            # (even a part of one sample)
            self.assertTrue(all(start < end for start, end in matchup.parts))
            flown = 300 * sum(end - start for start, end in matchup.parts)
            # (the lengths between samples cut the corners of turns)
            self.assertAlmostEqual(matchup.length / flown, 1, delta=0.03)
        # the animation shows each part in common, and no more
        shown = [
            packet["polyline"]["positions"]["cartographicDegrees"]
            for packet in self.get_json(f"/analyze/matchups/{self.task_id}/czml")
            if packet["id"].startswith("flight/0/matchup/")
        ]
        length = sum(GEOD.line_length(line[::3], line[1::3]) for line in shown)
        self.assertEqual(len(shown), sum(len(m.parts) for m in path.matchups))
        self.assertAlmostEqual(
            length / sum(m.length for m in path.matchups), 1, delta=0.01
        )

    def test_part_of_one_sample(self):
        path = pd.DataFrame(
            {
                "time": [0.0, 10, 20, 30, 40],
                "longitude": [179.7, 179.8, 179.9, -179.9, -179.8],
                "latitude": 0.0,
                "altitude": 1000.0,
                "length": [500.0, 1000, 1000, 1000, 500],
            }
        )
        observations = pd.DataFrame(
            {
                "satellite": "A",
                "instrument": "x",
                "sample": [0, 2, 4],
                "start": 100.0,
                "end": 110.0,
                "gap": 60.0,
                "platform_alt": 45.0,
            }
        )
        [matchup] = _match_passes(observations, path, START)
        self.assertEqual(matchup["parts"], [[0, 5], [15, 25], [35, 40]])
        positions = path[["time", "longitude", "latitude", "altitude"]].to_numpy()
        # (across the antimeridian the short way)
        part = _cut_path(positions.ravel().tolist(), 15, 25)
        np.testing.assert_allclose(
            part, [179.85, 0, 1000, 179.9, 0, 1000, 180, 0, 1000]
        )

    def test_antimeridian(self):
        # coverage across the antimeridian is of two polygons
        radar = RadarStation(name="Fiji", latitude=-17, longitude=179.5)
        flight = Flight(
            name="Pacific",
            waypoints=[
                Waypoint(latitude=-17, longitude=176),
                Waypoint(latitude=-17, longitude=-177),
            ],
            start=START + HOUR,
        )
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(
                radars=[radar],
                flights=[flight],
                sites=[Site(name="Dateline", latitude=-17.03, longitude=180)],
                end=START + 12 * HOUR,
            ),
            MatchupAnalysisResult,
        )
        self.assertEqual(len(result.cells.features), 2)
        self.assertEqual(set(map(tuple, result.cell_targets.values())), {(1,)})
        self.assertEqual(len(result.cell_targets), 2)
        self.assertGreater(result.summary.radar_matchups, 0)
        self.assertLess(result.flights[0].length, 800e3)
        self.assertEqual(result.flights[0].sites, [0])
        self.assertEqual(result.flights[0].radars, [1])

    def test_radar_above_the_height(self):
        peak = RadarStation(name="Peak", latitude=39, longitude=-108, elevation=3100)
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(radars=[RADAR, peak]),
            MatchupAnalysisResult,
        )
        self.assertEqual(result.summary.radars, 2)
        self.assertEqual(result.summary.blind_radars, 1)
        self.assertEqual(result.summary.matched_radars, 1)
        self.assertEqual(len(result.cells.features), 1)

    def test_flight_only(self):
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(flights=[FLIGHT], max_time_difference=0),
            MatchupAnalysisResult,
        )
        self.assertEqual(result.points.features, [])
        self.assertEqual(result.cells.features, [])
        self.assertIsNone(result.summary.site_matchups_per_day)
        self.assertEqual(result.summary.groups, [])
        # at once only
        for matchup in result.flights[0].matchups:
            self.assertEqual(matchup.time_difference, 0)

    def test_save_run(self):
        self.analysis_result("/analyze/matchups", matchup_request(sites=SITES))
        response = self.client.post(
            "/runs",
            json={
                "name": "Matchups",
                "analysis": "matchups",
                "taskId": self.task_id,
                "request": json.loads(
                    matchup_request(sites=SITES).model_dump_json(by_alias=True)
                ),
                "design": {},
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["summary"]["sites"], 3)
        self.client.delete(f"/runs/{response.json()['id']}")


class TestInvalidMatchups(TatcTestCase):
    def check(self, message: str, **options) -> None:
        """
        Checks a request is refused with a message.
        """
        request = json.loads(matchup_request(sites=SITES).model_dump_json())
        request.update(options)
        response = self.client.post("/analyze/matchups", json=request)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn(message, response.text)

    def test_invalid(self):
        flight = json.loads(FLIGHT.model_dump_json())
        self.check("At least one network", sites=[])
        self.check("No catalog network", networks=[{"id": "nowhere"}])
        self.check("not a network of surface", networks=[{"id": "jpss"}])
        self.check("no stations", networks=[{"id": "asos", "members": ["KZZZ"]}])
        self.check("listed once", networks=[{"id": "asos"}, {"id": "asos"}])
        self.check(
            "must start within", flights=[{**flight, "start": "2026-07-03T00:00:00Z"}]
        )
        self.check(
            "must end within", flights=[{**flight, "start": "2026-07-01T23:00:00Z"}]
        )
        for speed in (1e-2, 1e-5, 1e-9):
            self.check("must end within", flights=[{**flight, "ground_speed": speed}])
        self.check("must be unique", flights=[flight, flight])
        self.check(
            "two different waypoints",
            flights=[{**flight, "waypoints": flight["waypoints"][:1] * 2}],
        )
        self.check("in the region", sites=[], networks=[{"id": "tao"}], region=OKLAHOMA)
        self.check("Unknown", region="ZZZ", networks=[{"id": "asos"}])

    def test_limits(self):
        with mock.patch.object(limits, "MAX_MATCHUP_SITES", 50):
            self.check("Too many sites", networks=[{"id": "asos"}])
        self.check("at most", networks=[{"id": "usgs_streamgages"}])
        with mock.patch.object(limits, "MAX_MATCHUP_RADAR_LOAD", 100):
            self.check("radars times satellites", networks=[{"id": "nexrad"}])

    def test_sounders(self):
        sounder = LimbSounder(
            name="Limb",
            scan_elevations=[10e3, 50e3],
            scan_azimuth=0,
            scan_duration=timedelta(seconds=20),
        )
        orbit = WALKER.orbit
        with self.assertRaises(ValidationError):
            matchup_request(
                sites=SITES,
                satellites=[Satellite(name="S", orbit=orbit, instruments=[sounder])],
            )
        # skipped, of a satellite with other instruments
        result = self.analysis_result(
            "/analyze/matchups",
            matchup_request(
                sites=SITES[:1],
                radars=[RADAR],
                flights=[FLIGHT],
                satellites=[
                    Satellite(name="S", orbit=orbit, instruments=[sounder, WIDE])
                ],
            ),
            MatchupAnalysisResult,
        )
        self.assertEqual(result.timeline.instruments, ["Wide"])


class TestSurfaceNetworks(TatcTestCase):
    def test_list(self):
        networks = {n["id"]: n for n in self.get_json("/catalog/surface-networks")}
        self.assertEqual(networks["nexrad"]["kind"], "radar")
        self.assertEqual(networks["asos"]["kind"], "site")
        self.assertNotIn("ksat", networks)
        for key, network in networks.items():
            self.assertEqual(
                network["stations"], len(get_system(key).get_member_names())
            )


if __name__ == "__main__":
    unittest.main()
