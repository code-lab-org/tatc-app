"""
Browser tests of the forms of the satellite dialog, by the JSON of the
satellite or constellation they edit.
"""

import json

import pytest

from .helpers import (
    close_dialog,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    wait_for_dialog,
    wait_for_requests,
)

pytestmark = pytest.mark.no_globe

EPOCH = "2022-01-01T00:00:00Z"
CIRCULAR = {
    "type": "circular",
    "mean_altitude": 500e3,
    "inclination": 60,
    "epoch": EPOCH,
}


@pytest.fixture(name="edit")
def edit_satellite(page):
    """
    Opens the dialog to edit a satellite or constellation (the only one of
    the design), returning a function to get its edited JSON.
    """

    def edited() -> dict:
        return json.loads(page.input_value("#satellite-json-text"))

    def edit(system: dict):
        page.evaluate(
            """(system) => {
                tatc.design.satellites.splice(0);
                tatc.addSatellites([system]);
            }""",
            system,
        )
        wait_for_requests(page)
        page.click("#satellites a")
        page.click("#satellite-edit")
        wait_for_dialog(page, "#satellite-dialog")
        return edited

    if "active" not in (page.get_attribute("#nav-design-tab", "class") or ""):
        page.click("#nav-design-tab")
    # the forms need no globe: drawing the paths and footprints of hundreds of
    # satellites (of streets of coverage) takes seconds a frame without a GPU
    for option in ("#display-path", "#display-footprint"):
        set_checked(page, option, False)
    return edit


def field(page, container: str, label: str) -> str:
    """
    Gets the selector of the field with a label in a container.
    """
    target = page.locator(f"{container} label", has_text=label).first
    return "#" + target.get_attribute("for")


def validate(page) -> str:
    """
    Validates the edited system, returning the outcome shown.
    """
    page.click("#satellite-validate")
    wait_for_requests(page)
    return page.inner_text("#satellite-validation")


def test_precessing_orbit(page, edit):
    edited = edit({"type": "satellite", "name": "Sat", "orbit": CIRCULAR})
    page.click("#satellite-orbit-tab")
    page.select_option("#orbit-type", "precessing")
    set_value(page, field(page, "#orbit-fields", "Drift period"), 60)
    orbit = edited()["orbit"]
    assert orbit["local_time_period"] == 60 * 86400
    assert orbit["local_time_drift"] == "earlier"
    assert validate(page).startswith("Valid: 1 satellite")
    # no orbit drifts through the day in a day
    set_value(page, field(page, "#orbit-fields", "Drift period"), 1)
    assert "needs a faster precession" in validate(page)


def test_common_ground_track_delays(page, edit):
    edited = edit(
        {
            "type": "common_ground_track",
            "name": "C",
            "orbit": CIRCULAR,
            "delays": ["PT0S", "PT10M", "PT1H30M"],
        }
    )
    delays = field(page, "#platform-fields", "Delays")
    assert page.input_value(delays) == "0, 10, 90"
    set_value(page, delays, "0, 7.5 20")
    assert edited()["delays"] == [0, 450, 1200]
    assert validate(page).startswith("Valid: 3 member satellites")
    # an invalid list shows its error, and leaves the delays
    set_value(page, delays, "0, ten")
    assert "Not a number: ten" in page.inner_text("#platform-fields")
    assert edited()["delays"] == [0, 450, 1200]


def test_uneven_walker_planes(page, edit):
    # (without its distribution, as saved before it had a field)
    edited = edit(
        {
            "type": "walker",
            "name": "W",
            "orbit": CIRCULAR,
            "number_satellites": 5,
            "number_planes": 4,
        }
    )
    distribution = field(page, "#platform-fields", "Uneven planes")
    assert page.input_value(distribution) == '"fill"'
    page.select_option(distribution, '"spread"')
    assert edited()["distribution"] == "spread"
    assert validate(page).startswith("Valid: 5 member satellites")


def test_streets_of_coverage_by_elevation_angle(page, edit):
    edited = edit(
        {
            "type": "soc",
            "name": "S",
            "orbit": CIRCULAR,
            "swath_width": 2000e3,
            "packing_distance": 1,
        }
    )
    page.select_option(field(page, "#platform-fields", "Footprint"), '"elevation"')
    set_value(page, field(page, "#platform-fields", "Min. elevation angle"), 20)
    assert edited()["min_elevation_angle"] == 20
    assert "swath_width" not in edited()
    assert page.locator("#platform-fields label", has_text="Swath width").count() == 0
    assert validate(page).startswith("Valid: ")
    page.select_option(field(page, "#platform-fields", "Footprint"), '"swath"')
    assert "min_elevation_angle" not in edited()
    assert edited()["swath_width"] == 2000e3


def test_swath_width_follows_elevation_angle(page, edit):
    # TAT-C writes both the angle and the swath width that follows from it,
    # which would not agree at another altitude
    system = {
        "type": "soc",
        "name": "S",
        "orbit": CIRCULAR,
        "min_elevation_angle": 20,
        "packing_distance": 1,
    }
    written = page.request.post(
        page.evaluate("() => new URL('/validate/space-system', location).href"),
        data=system,
    ).json()["system"]
    assert written["swath_width"] > 0
    edited = edit(written)
    page.click("#satellite-orbit-tab")
    set_value(page, field(page, "#orbit-fields", "Altitude"), 800)
    assert "swath_width" not in edited()
    assert validate(page).startswith("Valid: ")


def test_pointed_instrument_is_swept(page, edit):
    # a new pointed instrument is swept, so that its swath has no gaps
    edited = edit({"type": "satellite", "name": "Sat", "orbit": CIRCULAR})
    page.click("#satellite-instruments-tab")
    page.select_option("#instrument-type", "pointed")
    swept = page.locator("#instrument-fields").get_by_label("Swept along track")
    assert swept.is_checked()
    assert edited()["instruments"][0]["is_swept"] is True
    assert validate(page).startswith("Valid: 1 satellite")
    swept.uncheck()
    assert edited()["instruments"][0]["is_swept"] is False
    close_dialog(page, "#satellite-dialog")
    # an instrument saved without the setting is not
    pointed = {
        "type": "pointed",
        "name": "Camera",
        "cross_track_field_of_view": 20,
        "along_track_field_of_view": 5,
    }
    edited = edit(
        {
            "type": "satellite",
            "name": "Sat",
            "orbit": CIRCULAR,
            "instruments": [pointed],
        }
    )
    page.click("#satellite-instruments-tab")
    assert not swept.is_checked()
    assert not edited()["instruments"][0].get("is_swept")


def test_attitude(page, edit):
    pointed = {
        "type": "pointed",
        "name": "Camera",
        "cross_track_field_of_view": 20,
        "along_track_field_of_view": 5,
        "velocity_frame": "inertial",
    }
    edited = edit(
        {
            "type": "satellite",
            "name": "Sat",
            "orbit": CIRCULAR,
            "instruments": [pointed],
        }
    )
    page.evaluate("() => { tatc.design.targets.splice(0); }")
    page.click("#satellite-attitude-tab")
    assert page.input_value("#attitude-type") == ""
    page.select_option("#attitude-type", "attitude")
    set_value(page, field(page, "#attitude-fields", "Roll"), 20)
    # the attitude takes over the velocity frame of the instruments, which
    # may not set it with an attitude
    assert edited()["attitude"] == {
        "type": "attitude",
        "roll_angle": 20,
        "pitch_angle": 0,
        "yaw_angle": 0,
        "velocity_frame": "inertial",
    }
    assert "velocity_frame" not in edited()["instruments"][0]
    assert validate(page).startswith("Valid: 1 satellite")

    page.select_option("#attitude-type", "target")
    assert page.is_disabled("#attitude-design-targets")
    assert "at least 1 item" in validate(page)
    targets = field(page, "#attitude-fields", "Targets")
    set_value(page, targets, "33.45, -112.07, 331\n0 0")
    assert edited()["attitude"]["targets"] == [
        {"latitude": 33.45, "longitude": -112.07, "elevation": 331},
        {"latitude": 0, "longitude": 0},
    ]
    assert edited()["attitude"]["velocity_frame"] == "inertial"
    assert validate(page).startswith("Valid: 1 satellite")
    set_value(page, targets, "-112.07, 33.45")
    assert "Latitudes are from -90 to 90" in page.inner_text("#attitude-fields")

    page.select_option("#attitude-type", "glint")
    assert validate(page).startswith("Valid: 1 satellite")
    page.select_option("#attitude-type", "")
    assert "attitude" not in edited()


def test_attitude_points_at_design_targets(page, edit):
    page.evaluate("() => { tatc.design.targets.splice(0); tatc.addTarget(10, 20); }")
    edited = edit({"type": "satellite", "name": "Sat", "orbit": CIRCULAR})
    page.click("#satellite-attitude-tab")
    page.select_option("#attitude-type", "target")
    assert edited()["attitude"]["targets"] == [{"latitude": 10, "longitude": 20}]
    # the attitude stays with the design, and its analyses run
    close_dialog(page, "#satellite-dialog")
    wait_for_requests(page)
    open_analysis_tab(page, "coverage", days=0.1)
    assert run_analysis(page) == ""


def test_attitude_set_in_json(page, edit):
    segment = {"start": EPOCH, "attitude": {"type": "attitude", "yaw_angle": 180}}
    edited = edit(
        {
            "type": "satellite",
            "name": "Sat",
            "orbit": CIRCULAR,
            "attitude": {"type": "schedule", "segments": [segment]},
        }
    )
    page.click("#satellite-attitude-tab")
    assert page.input_value("#attitude-type") == "schedule"
    assert edited()["attitude"]["segments"] == [segment]
    profile = {"type": "attitude", "roll_angle_profile": [[0, 0], [180, 10]]}
    page.click("#satellite-json-tab")
    page.fill("#satellite-json-text", json.dumps({**edited(), "attitude": profile}))
    page.click("#satellite-json-apply")
    wait_for_requests(page)
    page.click("#satellite-attitude-tab")
    assert "roll_angle_profile" in page.inner_text("#attitude-extra")
