import math

from tatc.schemas import (
    CircularOrbit,
    GeosynchronousOrbit,
    Instrument,
    InstrumentResources,
    MolniyaOrbit,
    Satellite,
    SpacecraftResources,
    WalkerConstellation,
)
from tatc.sizing import PowerSystem, SpacecraftSizing, size_spacecraft
from tatc.utils import SolarCycle, compute_orbit_lifetime

from .base import TatcTestCase

EPOCH = "2026-01-01T00:00:00Z"
RESOURCES = {"dry_mass": 150, "power": 200, "design_life": 5, "drag_area": 1}
POWER_SYSTEM = {
    "efficiency": 0.28,
    "specific_power": 60,
    "specific_energy": 150,
    "depth_of_discharge": 0.3,
}


class SizingTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.satellite = self.create_satellite(500e3)

    @staticmethod
    def create_satellite(altitude, **resources) -> Satellite:
        return Satellite(
            name="Sat",
            orbit=CircularOrbit(mean_altitude=altitude, inclination=97.4, epoch=EPOCH),
            resources=SpacecraftResources(**{**RESOURCES, **resources}),
        )

    def post(self, *satellites, assumptions=None, **options):
        return self.client.post(
            "/size/spacecraft",
            json={
                "satellites": [s.model_dump(mode="json") for s in satellites],
                "assumptions": assumptions or {},
                **options,
            },
        )

    def size(self, *satellites, **options) -> list:
        response = self.post(*satellites, **options)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_without_propulsion(self):
        (result,) = self.size(self.satellite)
        self.assertEqual(
            (result["name"], result["members"], result["missing"], result["problem"]),
            ("Sat", 1, [], None),
        )
        self.assertAlmostEqual(result["altitude"], 500e3, delta=1)
        size = result["size"]
        expected = size_spacecraft(self.satellite)
        self.assertEqual(size["dry_mass"], 150)
        self.assertEqual(size["launch_mass"], 150)
        self.assertEqual(size["propellant_mass"], 0)
        self.assertIsNone(size["budget"])
        self.assertEqual(size["lifetime"]["expected"], expected.lifetime)
        # its orbit decays before the end of its life
        self.assertLess(expected.lifetime, 5)
        self.assertEqual(size["violations"], expected.violations)
        self.assertEqual(set(size["violations"]), {"decay"})
        # a more active sun shortens the lifetime
        self.assertGreater(size["lifetime"]["low_activity"], expected.lifetime)
        self.assertLess(size["lifetime"]["high_activity"], expected.lifetime)
        orbit = self.satellite.orbit
        self.assertAlmostEqual(
            size["lifetime"]["low_activity"],
            compute_orbit_lifetime(
                orbit.get_semimajor_axis(),
                orbit.get_eccentricity(),
                orbit.get_inclination(),
                150 / 2.2,
                activity="low",
            ),
            places=6,
        )

    def test_with_propulsion(self):
        assumptions = SpacecraftSizing(
            specific_impulse=220,
            injection_altitude=450e3,
            other_delta_v=10,
            margin=0.1,
            disposal={"limit": 5},
        )
        (result,) = self.size(
            self.satellite, assumptions=assumptions.model_dump(mode="json")
        )
        expected = size_spacecraft(self.satellite, assumptions)
        size = result["size"]
        self.assertEqual(size["violations"], {})
        self.assertAlmostEqual(size["propellant_mass"], expected.propellant_mass)
        self.assertAlmostEqual(size["launch_mass"], 150 + expected.propellant_mass)
        self.assertAlmostEqual(size["budget"]["total"], expected.budget.total)
        self.assertGreater(size["budget"]["raising"], 0)
        self.assertGreater(size["budget"]["drag"], 0)
        # a launch mass that cannot hold the propellant
        (result,) = self.size(
            self.create_satellite(500e3, launch_mass=150.5),
            assumptions=assumptions.model_dump(mode="json"),
        )
        self.assertEqual(set(result["size"]["violations"]), {"propellant"})

    def test_long_lifetimes(self):
        # beyond what is computed (infinite), which JSON cannot represent
        (result,) = self.size(self.create_satellite(1200e3))
        self.assertEqual(
            result["size"]["lifetime"],
            {"expected": None, "low_activity": None, "high_activity": None},
        )
        self.assertEqual(set(result["size"]["violations"]), {"disposal"})
        # without a rule of disposal
        (result,) = self.size(
            self.create_satellite(1200e3), assumptions={"disposal": None}
        )
        self.assertEqual(result["size"]["violations"], {})

    def test_solar_cycle_and_start(self):
        for start in (None, "2030-01-01T00:00:00Z", "2030-01-01T00:00:00"):
            (result,) = self.size(
                self.satellite, assumptions={"activity": {}}, start=start
            )
            expected = size_spacecraft(
                self.satellite if start is None else self.at_epoch(2030),
                SpacecraftSizing(activity=SolarCycle()),
            )
            self.assertAlmostEqual(
                result["size"]["lifetime"]["expected"], expected.lifetime, places=6
            )

    def at_epoch(self, year) -> Satellite:
        satellite = self.satellite.model_dump(mode="json")
        satellite["orbit"]["epoch"] = f"{year}-01-01T00:00:00Z"
        return Satellite(**satellite)

    def test_constellation_from_payload(self):
        constellation = WalkerConstellation(
            name="Walker",
            orbit=CircularOrbit(mean_altitude=600e3, inclination=60, epoch=EPOCH),
            number_satellites=6,
            number_planes=3,
            instruments=[
                Instrument(name=name, resources=InstrumentResources(mass=10, power=20))
                for name in ("A", "B")
            ],
        )
        assumptions = {
            "payload_mass_fraction": 0.2,
            "payload_power_fraction": 0.4,
            "design_life": 3,
            "ballistic_coefficient": 80,
            "specific_impulse": 220,
            "power_system": POWER_SYSTEM,
        }
        (result,) = self.size(constellation, assumptions=assumptions)
        expected = size_spacecraft(
            constellation,
            SpacecraftSizing(
                **{**assumptions, "power_system": PowerSystem(**POWER_SYSTEM)}
            ),
        )
        self.assertEqual(result["members"], 6)
        size = result["size"]
        self.assertAlmostEqual(size["power"], 100)
        self.assertAlmostEqual(size["payload_power"], 40)
        # 100 kg by the payload, and the power system
        self.assertGreater(size["dry_mass"], 100)
        self.assertAlmostEqual(size["dry_mass"], expected.resources.dry_mass)
        self.assertAlmostEqual(
            size["power_system"]["array_area"], expected.power_system.array_area
        )

    def test_missing_values(self):
        bare = Satellite(name="Bare", orbit=self.satellite.orbit)
        results = self.size(bare, self.satellite)
        self.assertEqual(
            results[0]["missing"], ["dry mass", "design life", "drag area"]
        )
        self.assertIsNone(results[0]["size"])
        # others are still sized
        self.assertIsNotNone(results[1]["size"])
        # a share of the payload is of no use without the mass of the payload
        (result,) = self.size(
            bare,
            assumptions={
                "payload_mass_fraction": 0.2,
                "design_life": 5,
                "ballistic_coefficient": 80,
                "power_system": POWER_SYSTEM,
            },
        )
        self.assertEqual(result["missing"], ["dry mass", "power"])

    def test_orbits(self):
        geosynchronous = Satellite(
            name="GEO",
            orbit=GeosynchronousOrbit(longitude=0, epoch=EPOCH),
            resources=SpacecraftResources(**RESOURCES),
        )
        molniya = Satellite(
            name="Molniya",
            orbit=MolniyaOrbit(perigee_altitude=600e3, epoch=EPOCH),
            resources=SpacecraftResources(**RESOURCES),
        )
        results = self.size(
            geosynchronous,
            molniya,
            self.create_satellite(90e3),
            assumptions={"specific_impulse": 220},
        )
        self.assertEqual(results[0]["size"]["violations"], {})
        self.assertEqual(results[0]["size"]["budget"]["total"], 0)
        # orbits that sizing does not model are problems, not errors
        for result, message in zip(results[1:], ("near-circular", "below 100 km")):
            self.assertIsNone(result["size"])
            self.assertIn(message, result["problem"])
            self.assertTrue(math.isfinite(result["altitude"]))

    def test_invalid_requests(self):
        history = {
            "times": [EPOCH, "2027-01-01T00:00:00Z"],
            "indices": [0.5, 0.6],
            "then": "low",
        }
        for assumptions, message in (
            ({"design_life": 101}, "at most 100 years"),
            ({"disposal": {"limit": 1e6}}, "at most 100 years"),
            ({"activity": {"period": 1e-6}}, "at least 1 year"),
            (
                {"activity": history},
                "Histories of solar activity",
            ),
            ({"power_system": {}}, "Field required"),
            ({"unknown": 1}, "Extra inputs"),
        ):
            with self.subTest(assumptions=assumptions):
                response = self.post(self.satellite, assumptions=assumptions)
                self.assertEqual(response.status_code, 422)
                self.assertIn(message, response.text)
        response = self.post(self.create_satellite(500e3, design_life=1e5))
        self.assertEqual(response.status_code, 422)
        self.assertIn("The design life of 'Sat'", response.text)
        response = self.client.post("/size/spacecraft", json={"satellites": []})
        self.assertEqual(response.status_code, 422)

    def test_authentication(self):
        self.require_authentication()
        self.assertEqual(self.post(self.satellite).status_code, 401)
