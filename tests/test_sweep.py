import math
from unittest import mock

from tatc.schemas import (
    CircularOrbit,
    CommonGroundTrackConstellation,
    ConicalInstrument,
    Instrument,
    MOGConstellation,
    Satellite,
    SOCConstellation,
    SpacecraftResources,
    TrainConstellation,
    WalkerConstellation,
)
from tatc.sizing import size_spacecraft

from tatc_app import limits
from tatc_app.sweep import tasks
from tatc_app.sweep.costs import Spacecraft, get_plane_sizes, price_design
from tatc_app.sweep.schemas import SweepCosts, SweepRequest

from .base import TatcTestCase

EPOCH = "2026-01-01T00:00:00Z"


class SweepTestCase(TatcTestCase):
    def setUp(self):
        super().setUp()
        self.orbit = CircularOrbit(mean_altitude=600e3, inclination=60, epoch=EPOCH)
        self.fleet = WalkerConstellation(
            name="Fleet",
            orbit=self.orbit,
            number_satellites=4,
            number_planes=2,
            instruments=[Instrument(name="Camera", field_of_regard=100)],
            resources=SpacecraftResources(
                dry_mass=100, design_life=5, drag_area=0.5, specific_impulse=220
            ),
        )

    def create_request(self, *parameters, satellites=None, **options) -> dict:
        return {
            "satellites": [
                s.model_dump(mode="json") for s in satellites or [self.fleet]
            ],
            "start": EPOCH,
            "end": "2026-01-01T12:00:00Z",
            "points": {"method": "equally_spaced", "distance": 4000e3},
            "parameters": [
                {"system": system, "path": path, "values": values}
                for system, path, values in parameters
            ],
            **options,
        }

    def sweep(self, *parameters, **options) -> dict:
        request = SweepRequest.model_validate(
            self.create_request(*parameters, **options)
        )
        return self.analysis_result("/analyze/sweep", request)

    def assert_invalid(self, message: str, *parameters, **options):
        response = self.client.post(
            "/analyze/sweep", json=self.create_request(*parameters, **options)
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn(message, response.text)

    # --- Coverage ---

    def test_designs_match_coverage(self):
        # chunks of points, to add up the metrics of each
        with mock.patch("tatc_app.analysis.endpoints.CHUNK_SIZE", 10):
            result = self.sweep(
                (0, "number_satellites", [2, 4]),
                (0, "orbit.mean_altitude", [500e3, 700e3]),
                event_response={"deadline": 7200},
            )
        self.assertIsNotNone(result["tatc_version"])
        summary = result["summary"]
        self.assertEqual(
            summary["parameters"],
            [
                {"system": "Fleet", "path": "number_satellites"},
                {"system": "Fleet", "path": "orbit.mean_altitude"},
            ],
        )
        self.assertGreater(summary["points"], 10)
        # the last parameter varies fastest
        self.assertEqual(
            [design["values"] for design in summary["designs"]],
            [[2, 500e3], [2, 700e3], [4, 500e3], [4, 700e3]],
        )
        for design in (summary["designs"][0], summary["designs"][3]):
            satellites, altitude = design["values"]
            fleet = self.fleet.model_dump(mode="json")
            fleet["number_satellites"] = satellites
            fleet["orbit"]["mean_altitude"] = altitude
            request = self.create_request(event_response={"deadline": 7200})
            del request["parameters"]
            response = self.client.post(
                "/analyze/coverage",
                json={
                    **request,
                    "satellites": [fleet],
                    "cells": {"method": "equally_spaced", "distance": 4000e3},
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            coverage = self.get_json(f"/analyze/coverage/{response.json()['task_id']}")
            expected = coverage["summary"]
            metrics = design["metrics"]
            self.assertEqual(design["satellites"], satellites)
            self.assertAlmostEqual(metrics["observed"], expected["observed"])
            self.assertAlmostEqual(metrics["revisited"], expected["revisited"])
            self.assertAlmostEqual(
                metrics["revisit"], expected["revisit"]["mean"], places=2
            )
            response = expected["event_response"]
            self.assertAlmostEqual(
                metrics["response"], response["response"]["mean"], places=2
            )
            self.assertAlmostEqual(
                metrics["within_deadline"], response["within_deadline"]
            )

    def test_parameters(self):
        # of several systems, a duration, a time of day, and a property not set
        train = TrainConstellation(
            name="Train",
            orbit={
                "type": "sso",
                "mean_altitude": 700e3,
                "equator_crossing_time": "10:30:00",
                "epoch": EPOCH,
            },
            number_satellites=2,
            interval=600,
        )
        request = SweepRequest.model_validate(
            self.create_request(
                (1, "interval", [60, 90.5]),
                (1, "orbit.equator_crossing_time", ["09:00", "13:30"]),
                (1, "resources.dry_mass", [50]),
                (0, "instruments.0.field_of_regard", [30, 60]),
                satellites=[self.fleet, train],
            )
        )
        designs = request.build_designs()
        self.assertEqual(len(designs), 8)
        self.assertEqual({design.problem for design in designs}, {None})
        fleet, last = designs[-1].systems
        self.assertEqual(fleet.instruments[0].field_of_regard, 60)
        self.assertEqual(last.interval.total_seconds(), 90.5)
        self.assertEqual(last.orbit.equator_crossing_time.isoformat(), "13:30:00")
        self.assertEqual(last.resources.dry_mass, 50)
        # the first design keeps its own values
        fleet, first = designs[0].systems
        self.assertEqual(fleet.instruments[0].field_of_regard, 30)
        self.assertEqual(first.interval.total_seconds(), 60)
        self.assertEqual(request.get_swept_systems(), [0, 1])

    def test_derived_properties(self):
        # TAT-C derives the field of regard of a cone, and the swath width of
        # streets of coverage, for the values of each design
        scanner = {
            "type": "conical",
            "name": "Scanner",
            "cone_angle": 20,
            "along_track_field_of_view": 2,
        }
        satellite = {
            "type": "satellite",
            "name": "S",
            "orbit": {"type": "circular", "mean_altitude": 600e3, "epoch": EPOCH},
            "instruments": [scanner],
        }
        streets = {
            "type": "soc",
            "name": "Streets",
            "orbit": {"type": "circular", "mean_altitude": 800e3, "inclination": 88},
            "min_elevation_angle": 20,
            "packing_distance": 0.9,
        }

        def build(system, path, values):
            request = SweepRequest.model_validate(
                {
                    **self.create_request((0, path, values)),
                    "satellites": [system],
                }
            )
            return request.build_designs()

        for design in build(satellite, "instruments.0.cone_angle", [20, 45]):
            self.assertIsNone(design.problem)
            self.assertEqual(
                design.systems[0].instruments[0].field_of_regard,
                ConicalInstrument(
                    **scanner | {"cone_angle": design.values[0]}
                ).field_of_regard,
            )
        for path, values in (
            ("orbit.mean_altitude", [800e3, 1200e3]),
            ("min_elevation_angle", [20, 40]),
        ):
            designs = build(streets, path, values)
            self.assertEqual([d.problem for d in designs], [None, None])
            widths = [design.systems[0].swath_width for design in designs]
            self.assertGreater(abs(widths[1] - widths[0]), 1e5)
        # a field of regard that is given stays, so a cone may be outside of it
        scanner["field_of_regard"] = 50
        valid, outside = build(satellite, "instruments.0.cone_angle", [20, 45])
        self.assertIsNone(valid.problem)
        self.assertIn("outside its field of regard", outside.problem)

    def test_properties_not_set(self):
        # nested in others that are not set, or in default instruments
        self.fleet.communications = None
        for path, value, get in (
            (
                "communications.generation.rate",
                5e6,
                lambda s: s.communications.generation.rate,
            ),
            (
                "instruments.0.field_of_regard",
                40,
                lambda s: s.instruments[0].field_of_regard,
            ),
        ):
            request = self.create_request((0, path, [value]))
            del request["satellites"][0]["instruments"]
            design = SweepRequest.model_validate(request).build_designs()[0]
            self.assertIsNone(design.problem)
            self.assertEqual(get(design.systems[0]), value)
        self.assert_invalid(
            "communications.generatio: Extra inputs are not permitted",
            (0, "communications.generatio.rate", [1]),
        )

    def test_designs_not_valid(self):
        result = self.sweep((0, "number_planes", [2, 5]))
        valid, invalid = result["summary"]["designs"]
        self.assertNotIn("problem", valid)
        self.assertGreater(valid["metrics"]["observed"], 0)
        self.assertIn("exceeds", invalid["problem"])
        self.assertNotIn("metrics", invalid)
        self.assertNotIn("size", invalid)

    def test_design_that_fails(self):
        # one that fails as it is analyzed does not fail the others
        collect = tasks.collect_sized_observations

        def fail(points, satellites, *args):
            if len(satellites) == 2:
                raise ValueError("Cannot analyze.")
            return collect(points, satellites, *args)

        with mock.patch.object(tasks, "collect_sized_observations", fail):
            result = self.sweep((0, "number_satellites", [2, 3]))
        failed, other = result["summary"]["designs"]
        self.assertEqual(failed["problem"], "Cannot analyze.")
        self.assertNotIn("metrics", failed)
        self.assertNotIn("size", failed)
        self.assertIn("metrics", other)

    def test_invalid_requests(self):
        altitude = (0, "orbit.mean_altitude", [500e3])
        for message, *parameters in (
            ("no property 'orbit.altitud'", (0, "orbit.altitud", [1])),
            ("no property 'resources.dry", (0, "resources.dry_mas", [1])),
            ("no property 'instruments.1", (0, "instruments.1.field_of_regard", [1])),
            ("has several values", (0, "orbit", [1])),
            ("cannot be swept", (0, "name", ["Other"])),
            ("cannot be swept", (0, "orbit.type", ["tle"])),
            ("is of system 1", (1, "number_satellites", [2])),
            ("may be swept once", altitude, altitude),
            (
                "'resources.dry_mass' is part of 'resources'",
                (0, "resources", [1, 2]),
                (0, "resources.dry_mass", [1, 2]),
            ),
            (
                "'orbit.mean_altitude' is part of 'orbit'",
                altitude,
                (0, "orbit", [1, 2]),
            ),
            (
                "may be swept once",
                (0, "instruments.0.field_of_regard", [90]),
                (0, "instruments.00.field_of_regard", [80]),
            ),
            ("must differ", (0, "number_satellites", [2, 2])),
            ("No design of the sweep is valid", (0, "number_planes", [9])),
            ("should match pattern", (0, "orbit..mean_altitude", [1])),
            ("at least 1 item", (0, "number_satellites", [])),
            ("design life", (0, "resources.design_life", [101])),
        ):
            with self.subTest(message=message, parameters=parameters):
                self.assert_invalid(message, *parameters)
        # (without resources, so that there is no property of them to find)
        self.assert_invalid(
            "is part of",
            (0, "resources", [1, 2]),
            (0, "resources.dry_mass", [1, 2]),
            satellites=[self.fleet.model_copy(update={"resources": None})],
        )
        self.assert_invalid("at least 1 item")
        self.assert_invalid("at most 4 items", *[altitude] * 5)
        self.assert_invalid("missionYears", altitude, costs={"development": 1})
        self.assert_invalid("start must precede end", altitude, end=EPOCH)

    def test_limits(self):
        parameter = (0, "number_satellites", [2, 3, 4])
        with mock.patch.object(limits, "MAX_SWEEP_DESIGNS", 2):
            self.assert_invalid("Too many designs: 3", parameter)
        with mock.patch.object(limits, "MAX_SWEEP_POINTS", 20):
            self.assert_invalid("Too many points: 3 designs", parameter)
        with mock.patch.object(limits, "MAX_POINTS", 1):
            self.assert_invalid(
                "Too many points: 2 listed",
                parameter,
                points=[
                    {"id": i, "latitude": 0, "longitude": 10 * i} for i in range(2)
                ],
            )

    # --- Size and cost ---

    def test_size_and_cost(self):
        other = Satellite(name="Other", orbit=self.orbit)
        result = self.sweep(
            (0, "number_satellites", [4]),
            (0, "orbit.mean_altitude", [600e3, 1500e3]),
            satellites=[self.fleet, other],
            costs={
                "missionYears": 5,
                "development": 50,
                "development_per_kg": 0.1,
                "first_unit": 10,
                "learning_rate": 0.9,
                "per_launch": 20,
                "launch_per_kg": 0.01,
                "operations_per_year": 2,
                "operations_per_satellite_year": 0.5,
            },
        )
        low, high = result["summary"]["designs"]
        # all satellites observe, but only those swept are sized and priced
        self.assertEqual(low["satellites"], 5)
        size, cost = low["size"], low["size"]["cost"]
        self.assertEqual(size["planes"], 2)
        self.assertEqual(size["dry_mass"], 400)
        launch_mass = size_spacecraft(self.fleet).resources.launch_mass
        self.assertGreater(launch_mass, 100)
        self.assertAlmostEqual(size["launch_mass"], 4 * launch_mass)
        self.assertEqual((cost["units"], cost["launches"]), (4, 2))
        self.assertAlmostEqual(cost["development"], 60)
        units = sum(k ** math.log2(0.9) for k in range(1, 5))
        self.assertAlmostEqual(cost["production"], 10 * units)
        self.assertAlmostEqual(cost["launch"], 40 + 0.04 * launch_mass)
        self.assertAlmostEqual(cost["operations"], 5 * (2 + 4 * 0.5))
        self.assertAlmostEqual(
            cost["total"],
            sum(cost[k] for k in ("development", "production", "launch", "operations")),
        )
        # higher orbits need more propellant to leave
        self.assertGreater(high["size"]["launch_mass"], size["launch_mass"])
        self.assertGreater(high["size"]["cost"]["launch"], cost["launch"])

    def test_names_of_swept_systems(self):
        # (a satellite and a constellation, whose members have other names)
        satellites = [self.fleet, Satellite(name="Fleet", orbit=self.orbit)]
        satellites[1].instruments = self.fleet.instruments
        altitude = [(i, "orbit.mean_altitude", [500e3, 600e3]) for i in range(2)]
        self.assert_invalid(
            "'Fleet' is the name of several", *altitude, satellites=satellites
        )
        # only one is sized
        result = self.sweep(altitude[0], satellites=satellites)
        self.assertEqual(result["summary"]["designs"][0]["size"]["planes"], 2)

    def test_violations_and_missing(self):
        # (with no propulsion to hold its orbit)
        self.fleet.resources = SpacecraftResources(
            dry_mass=100, design_life=5, drag_area=1
        )
        (design,) = self.sweep((0, "orbit.mean_altitude", [350e3]))["summary"][
            "designs"
        ]
        self.assertEqual(design["size"]["violations"], {"Fleet": ["decay"]})
        self.assertNotIn("cost", design["size"])
        # costs that need no mass do without the size
        self.fleet.resources = None
        costs = {"mission_years": 5, "first_unit": 1}
        for needs, costs in (
            (False, costs),
            (True, {**costs, "launch_per_kg": 1}),
            (True, {**costs, "first_unit_per_kg": 1}),
        ):
            result = self.sweep((0, "number_satellites", [4]), costs=costs)
            size = result["summary"]["designs"][0]["size"]
            self.assertIn("needs its dry mass, design life", size["notes"][0])
            self.assertNotIn("launch_mass", size)
            self.assertEqual("cost" in size, not needs)
            self.assertEqual(len(size["notes"]), 2 if needs else 1)
        # assumptions stand in for what is not given
        result = self.sweep(
            (0, "number_satellites", [4]),
            costs=costs,
            sizing={"assumptions": {"dry_mass": 80, "design_life": 3, "drag_area": 1}},
        )
        size = result["summary"]["designs"][0]["size"]
        self.assertEqual(size["dry_mass"], 320)
        self.assertEqual(size["cost"]["units"], 8)

    def test_launches(self):
        def price(planes, mass=100, life=None, **costs):
            return price_design(
                {"A": Spacecraft(planes, mass, mass, life)},
                SweepCosts(mission_years=10, per_launch=1, **costs),
            )

        self.assertEqual(price([4, 4]).launches, 2)
        self.assertEqual(price([4, 4], satellites_per_launch=3).launches, 4)
        self.assertEqual(price([4, 4], mass_per_launch=150).launches, 8)
        with self.assertRaises(ValueError):
            price([4, 4], mass_per_launch=50)
        # satellites are replaced at the end of their design life
        self.assertEqual(price([2], life=10).units, 2)
        self.assertEqual(price([2], life=4).units, 6)

    def test_planes(self):
        def count(constellation, **options):
            return get_plane_sizes(constellation(name="C", orbit=self.orbit, **options))

        self.assertEqual(count(Satellite), [1])
        self.assertEqual(
            count(WalkerConstellation, number_satellites=7, number_planes=3),
            [3, 3, 1],
        )
        self.assertEqual(
            count(TrainConstellation, number_satellites=3, interval=600), [3]
        )
        self.assertEqual(
            count(
                MOGConstellation,
                number_satellites=3,
                parallel_axis=50e3,
                transverse_axis=25e3,
            ),
            [3],
        )
        self.assertEqual(count(CommonGroundTrackConstellation, delays=[0, 600]), [1, 1])
        streets = count(SOCConstellation, swath_width=3000e3, packing_distance=0.8)
        self.assertGreater(len(streets), 1)
        self.assertEqual(len(set(streets)), 1)

    # --- Saved runs ---

    def test_save_run(self):
        request = self.create_request((0, "number_satellites", [2, 4]))
        task = self.run_analysis("/analyze/sweep", SweepRequest.model_validate(request))
        response = self.client.post(
            "/runs",
            json={
                "name": "Sweep",
                "analysis": "sweep",
                "taskId": task["task_id"],
                "request": request,
                "design": {"satellites": []},
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertEqual(
            [design["values"] for design in saved["summary"]["designs"]], [[2], [4]]
        )
        self.assertIsNotNone(saved["tatc_version"])
        self.client.delete(f"/runs/{saved['id']}")
