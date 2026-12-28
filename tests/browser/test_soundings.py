"""
Browser tests of sounders (radio occultation, limb, and GNSS reflectometry
instruments): their forms, and analyses of their soundings.
"""

import json

import pytest

from .helpers import (
    analysis_error,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    show_results,
    wait_for_animation,
    wait_for_dialog,
    wait_for_requests,
)

ORBIT = {
    "type": "circular",
    "mean_altitude": 550000,
    "inclination": 60,
    "epoch": "2026-01-01T00:00:00Z",
}
CAMERA = {"type": "instrument", "name": "Camera", "field_of_regard": 60}
SCANNER = {
    "type": "limb",
    "name": "Scanner",
    "scan_elevations": [10000, 50000, 90000],
    "scan_azimuth": 0,
    "scan_duration": 60,
}


def set_design(page, *systems) -> None:
    """
    Replaces the satellites of the design.
    """
    page.evaluate(
        """(systems) => {
            tatc.design.satellites.splice(0);
            tatc.addSatellites(systems);
        }""",
        [
            {"type": "satellite", "name": name, "orbit": ORBIT, "instruments": sensors}
            for name, sensors in systems
        ],
    )
    wait_for_requests(page)


@pytest.mark.no_globe
def test_forms(page):
    set_design(page, ("Sat", [CAMERA]))
    if "active" not in (page.get_attribute("#nav-design-tab", "class") or ""):
        page.click("#nav-design-tab")
    page.click("#satellites a")
    page.click("#satellite-edit")
    wait_for_dialog(page, "#satellite-dialog")
    page.click("#satellite-instruments-tab")

    def edited() -> dict:
        return json.loads(page.input_value("#satellite-json-text"))["instruments"][0]

    def validate() -> str:
        page.click("#satellite-validate")
        wait_for_requests(page)
        return page.inner_text("#satellite-validation")

    fields = page.locator("#instrument-fields")
    kinds = page.locator("#satellite-dialog select:has(option[value=occultation])")
    for kind in ("limb", "reflectometry", "occultation"):
        kinds.select_option(kind)
        assert edited()["type"] == kind
        assert validate().startswith("Valid: 1 satellite")
    # the signals received are any number of constellations
    assert edited()["constellations"] == ["gps", "galileo"]
    fields.get_by_label("GLONASS").check()
    fields.get_by_label("GPS").uncheck()
    assert sorted(edited()["constellations"]) == ["galileo", "glonass"]
    assert validate().startswith("Valid: 1 satellite")


def test_soundings(page):
    set_design(page, ("Limb", [CAMERA, SCANNER]), ("Imager", [CAMERA]))
    open_analysis_tab(page, "soundings")
    set_value(page, "#soundings-radius", 0)
    assert "radius" in analysis_error(page)
    set_value(page, "#soundings-radius", 500)
    set_checked(page, "#member-value-enabled")
    assert run_analysis(page) == ""
    # a satellite without a sounder is left out, and the page says so
    assert page.inner_text("#analysis-skipped") == "Leaves out Imager, with no sounder."
    assert wait_for_animation(page)["entities"] == ["sat/Limb"]
    assert page.is_visible("#legend-soundings")
    page.select_option("#soundings-mode", "soundings")
    shown = show_results(page)
    assert shown["rows"] > 0
    # (one scan a minute, over a quarter of a day)
    assert "360 anywhere" in shown["summary"]
    assert "Soundings by latitude" in shown["summary"]
    assert "Limb scans" in shown["summary"]
    assert "Value of each member" in shown["summary"]
    # another analysis has no soundings to show
    open_analysis_tab(page, "coverage")
    assert not page.is_visible("#analysis-skipped")
    assert run_analysis(page) == ""
    wait_for_animation(page)
    assert not page.is_visible("#legend-soundings")


@pytest.mark.no_globe
def test_sounders_have_no_coverage(page):
    set_design(page, ("Limb", [SCANNER]))
    open_analysis_tab(page, "coverage")
    assert "only sounders" in analysis_error(page)
    set_design(page, ("Imager", [CAMERA]))
    open_analysis_tab(page, "soundings")
    assert "at least one satellite with a sounder" in analysis_error(page)
