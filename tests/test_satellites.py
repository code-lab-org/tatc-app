import unittest
from collections import Counter

from pydantic import TypeAdapter
from tatc.catalog import get_entry
from tatc.schemas import (
    CircularOrbit,
    CommonGroundTrackConstellation,
    GeneralPerturbationsOrbit,
    MOGConstellation,
    Satellite,
    SOCConstellation,
    TrainConstellation,
    WalkerConstellation,
)

from tatc_app.satellites import SpaceSystemInput, expand_members, generate_members

from .base import TatcTestCase

TLE = [
    "1 25544U 98067A   21156.30527927  .00003432  00000-0  70541-4 0  9993",
    "2 25544  51.6455  41.4969 0003508  68.0432  78.3395 15.48957534286754",
]
EPOCH = "2022-01-01T00:00:00Z"

ORBITS = {
    "tle": {"type": "tle", "tle": TLE},
    "circular": {
        "type": "circular",
        "altitude": 500e3,
        "inclination": 45,
        "epoch": EPOCH,
    },
    "sso": {
        "type": "sso",
        "altitude": 705e3,
        "equator_crossing_time": "10:30",
        "equator_crossing_ascending": False,
        "epoch": EPOCH,
    },
    "keplerian": {
        "type": "keplerian",
        "semimajor_axis": 7000e3,
        "eccentricity": 0.01,
        "inclination": 60,
        "epoch": EPOCH,
    },
    "geosynchronous": {"type": "geosynchronous", "longitude": -75, "epoch": EPOCH},
    "molniya": {"type": "molniya", "perigee_altitude": 600e3, "epoch": EPOCH},
    "tundra": {"type": "tundra", "perigee_altitude": 25000e3, "epoch": EPOCH},
    "repeat": {
        "type": "repeat",
        "revolutions": 233,
        "days": 16,
        "ascending_node": {"time": EPOCH, "longitude": 0},
    },
    "precessing": {
        "type": "precessing",
        "mean_altitude": 500e3,
        "equator_crossing_time": "10:30",
        "local_time_period": 90 * 86400,
        "epoch": EPOCH,
    },
    "gp": GeneralPerturbationsOrbit.from_tle(TLE).model_dump(mode="json"),
}

INSTRUMENTS = [
    {"type": "instrument", "name": "Simple", "field_of_regard": 100},
    {
        "type": "pointed",
        "name": "Pointed",
        "cross_track_field_of_view": 30,
        "along_track_field_of_view": 2,
        "roll_angle": 5,
    },
    {
        "type": "conical",
        "name": "Conical",
        "cone_angle": 45,
        "along_track_field_of_view": 2,
    },
]

adapter = TypeAdapter(SpaceSystemInput)


class SpaceSystemSchemaTestCase(unittest.TestCase):

    def test_every_instrument_type(self):
        system = adapter.validate_python(
            {"name": "Sat", "orbit": ORBITS["circular"], "instruments": INSTRUMENTS}
        )
        self.assertEqual(
            [type(i).__name__ for i in system.instruments],
            ["Instrument", "PointedInstrument", "ConicalInstrument"],
        )
        # instrument types survive serialization to tasks
        copy = Satellite.model_validate_json(system.model_dump_json())
        self.assertEqual(
            [i.type for i in copy.instruments], ["instrument", "pointed", "conical"]
        )

    def test_walker(self):
        system = adapter.validate_python(
            {
                "type": "walker",
                "name": "W",
                "orbit": ORBITS["circular"],
                "configuration": "star",
                "number_satellites": 6,
                "number_planes": 3,
                "relative_spacing": 1,
                "seam_spacing": 30,
            }
        )
        self.assertIsInstance(system, WalkerConstellation)
        self.assertEqual(len(generate_members(system)), 6)

    def test_uneven_walker(self):
        walker = {
            "type": "walker",
            "name": "W",
            "orbit": ORBITS["circular"],
            "number_satellites": 5,
            "number_planes": 4,
        }
        for distribution, sizes in ((None, [2, 2, 1]), ("spread", [2, 1, 1, 1])):
            if distribution:
                walker["distribution"] = distribution
            with self.subTest(distribution=distribution):
                members = generate_members(adapter.validate_python(walker))
                planes = Counter(
                    round(m.orbit.right_ascension_ascending_node, 6) for m in members
                )
                self.assertEqual(sorted(planes.values(), reverse=True), sizes)

    def test_common_ground_track(self):
        system = adapter.validate_python(
            {
                "type": "common_ground_track",
                "name": "C",
                "orbit": ORBITS["repeat"],
                "delays": [0, 600, "PT1H"],
            }
        )
        self.assertIsInstance(system, CommonGroundTrackConstellation)
        self.assertEqual(
            [m.name for m in generate_members(system)], ["C 1", "C 2", "C 3"]
        )

    def test_train(self):
        system = adapter.validate_python(
            {
                "type": "train",
                "name": "T",
                "orbit": ORBITS["sso"],
                "number_satellites": 3,
                "interval": "PT5M",
            }
        )
        self.assertIsInstance(system, TrainConstellation)
        self.assertEqual(len(generate_members(system)), 3)

    def test_mog(self):
        system = adapter.validate_python(
            {
                "type": "mog",
                "name": "M",
                "orbit": ORBITS["circular"],
                "parallel_axis": 50e3,
                "transverse_axis": 25e3,
                "number_satellites": 4,
            }
        )
        self.assertIsInstance(system, MOGConstellation)
        self.assertEqual(len(generate_members(system)), 4)

    def test_soc(self):
        for inclination, polar in ((60, None), (98, True)):
            with self.subTest(inclination=inclination):
                system = adapter.validate_python(
                    {
                        "type": "soc",
                        "name": "S",
                        "orbit": {**ORBITS["circular"], "inclination": inclination},
                        "swath_width": 2000e3,
                        "packing_distance": 1,
                        "polar": polar,
                    }
                )
                self.assertIsInstance(system, SOCConstellation)
                self.assertGreater(len(generate_members(system)), 1)

    def test_soc_by_elevation_angle(self):
        soc = {
            "type": "soc",
            "name": "S",
            "orbit": ORBITS["circular"],
            "min_elevation_angle": 20,
            "packing_distance": 1,
        }
        system = adapter.validate_python(soc)
        self.assertGreater(system.swath_width, 0)
        # a higher angle has smaller footprints, so more satellites
        higher = adapter.validate_python({**soc, "min_elevation_angle": 40})
        self.assertGreater(len(generate_members(higher)), len(generate_members(system)))

    def test_duplicate_member_names_rejected(self):
        satellite = adapter.validate_python({"name": "Sat", "orbit": ORBITS["tle"]})
        with self.assertRaisesRegex(ValueError, "Duplicate satellite name"):
            expand_members([satellite, satellite])


class ValidateSpaceSystemTestCase(TatcTestCase):
    def test_validate_walker(self):
        response = self.client.post(
            "/validate/space-system",
            json={
                "type": "walker",
                "name": "W",
                "orbit": ORBITS["circular"],
                "number_satellites": 4,
                "number_planes": 2,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        members = response.json()["members"]
        self.assertEqual(len(members), 4)
        self.assertAlmostEqual(members[0]["altitude"], 500e3, delta=20e3)
        self.assertAlmostEqual(members[0]["inclination"], 45, delta=0.5)

    def test_validate_every_orbit_type(self):
        for orbit_type, orbit in ORBITS.items():
            with self.subTest(orbit_type=orbit_type):
                response = self.client.post(
                    "/validate/space-system", json={"name": "Sat", "orbit": orbit}
                )
                self.assertEqual(response.status_code, 200, response.text)
                member = response.json()["members"][0]
                self.assertEqual(member["orbit_type"], orbit_type)
                self.assertIsNotNone(member["period"])

    def test_validate_sounders(self):
        # (analyses of soundings accept them)
        orbit = CircularOrbit(altitude=500e3, inclination=45, epoch=EPOCH)
        for entry in ("mls", "tgrs", "ddmi"):
            sounder = get_entry(entry).to_satellite(orbit).instruments[0]
            instrument = sounder.model_dump(mode="json")
            with self.subTest(instrument=instrument["type"]):
                response = self.client.post(
                    "/validate/space-system",
                    json={
                        "name": "Sat",
                        "orbit": ORBITS["circular"],
                        "instruments": [INSTRUMENTS[0], instrument],
                    },
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(
                    response.json()["members"][0]["instruments"],
                    [INSTRUMENTS[0]["name"], instrument["name"]],
                )

    def test_validate_invalid(self):
        response = self.client.post(
            "/validate/space-system",
            json={
                "name": "Sat",
                "orbit": {**ORBITS["circular"], "altitude": -7000e3},
            },
        )
        self.assertEqual(response.status_code, 422)
