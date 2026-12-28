"""
Browser tests of spacecraft sizing: its dialog, the Spacecraft tab of the
satellite dialog, and the assumptions of the design.
"""

import json

import pytest

from .helpers import close_dialog, wait_for_dialog, wait_for_requests

pytestmark = pytest.mark.no_globe


def fill(page, container: str, label: str, value: str) -> None:
    """
    Fills the field with a label in a container.
    """
    field = page.locator(container).get_by_label(label, exact=False).first
    field.fill(value)
    field.blur()


def open_sizing(page) -> None:
    """
    Opens the sizing dialog of the Design tab.
    """
    if "active" not in (page.get_attribute("#nav-design-tab", "class") or ""):
        page.click("#nav-design-tab")
    page.click("#sizing-open")
    wait_for_dialog(page, "#sizing-dialog")
    wait_for_requests(page)


def results(page) -> str:
    """
    Gets the text of the results, once sized.
    """
    wait_for_requests(page)
    return page.inner_text("#sizing-results")


def test_sizing(page):
    open_sizing(page)
    assert "Missing: dry mass, design life, drag area." in results(page)
    assert page.is_disabled("#sizing-csv")
    # a satellite is edited over the dialog, then sized again
    page.click("#sizing-results button")
    wait_for_dialog(page, "#satellite-dialog")
    page.wait_for_selector("#satellite-spacecraft.active")
    for label, value in (("Dry mass", "150"), ("Drag area", "1"), ("Power", "200")):
        fill(page, "#spacecraft-fields", label, value)
    close_dialog(page, "#satellite-dialog")
    assert "Missing: design life." in results(page)
    assert page.evaluate("() => $('body').hasClass('modal-open')")
    # what it does not give follows from the assumptions
    fill(page, "#sizing-default-fields", "Design life", "5")
    assert "decays before the end of its life" in results(page)
    fill(page, "#sizing-default-fields", "Specific impulse", "220")
    text = results(page)
    assert "Feasible" in text
    assert "Velocity budget" in text
    assert "Array area" not in text
    # the power system needs values without defaults
    page.locator("#sizing-fields").get_by_label("Solar arrays").select_option(
        label="Sized"
    )
    assert "enter: array efficiency, array power" in page.inner_text("#sizing-error")
    assert results(page) == ""
    for label, value in (
        ("Array efficiency", "28"),
        ("Array power", "60"),
        ("Battery energy", "150"),
        ("Battery discharge", "30"),
    ):
        fill(page, "#sizing-fields", label, value)
    assert "Array area" in results(page)
    assert not page.is_visible("#sizing-error")
    with page.expect_download() as download:
        page.click("#sizing-csv")
    with open(download.value.path(), encoding="utf-8") as file:
        header, row = file.read().splitlines()
    values = dict(zip(header.split(","), row.split(",")))
    assert values["dry_mass"] == "150"
    assert float(values["array_area"]) > 0
    # invalid values are refused
    fill(page, "#sizing-default-fields", "Design life", "500")
    wait_for_requests(page)
    assert "at most 100 years" in page.inner_text("#sizing-error")


def test_assumptions_are_part_of_the_design(page):
    open_sizing(page)
    fields = page.locator("#sizing-fields")
    fields.get_by_label("Solar activity").select_option(label="Solar cycle")
    fields.get_by_label("Leave orbit").select_option(label="No rule")
    fill(page, "#sizing-fields", "Launch altitude", "400")
    fill(page, "#sizing-default-fields", "Instruments' mass", "20")
    wait_for_requests(page)
    close_dialog(page, "#sizing-dialog")
    expected = {
        "assumptions": {
            "activity": {},
            "disposal": None,
            "injection_altitude": 400e3,
            "payload_mass_fraction": 0.2,
        }
    }
    with page.expect_download() as download:
        page.click("#design-export")
    with open(download.value.path(), encoding="utf-8") as file:
        assert json.load(file)["sizing"] == expected
    # and stored in the browser
    page.reload()
    page.wait_for_selector("#satellites .list-group-item", state="attached")
    wait_for_requests(page)
    open_sizing(page)
    assert page.evaluate("() => tatc.design.sizing") == expected
    assert fields.get_by_label("Solar activity").input_value() == '"cycle"'
    assert fields.get_by_label("Leave orbit").input_value() == "null"


def test_masses_of_instruments(page):
    page.click("#nav-design-tab")
    page.click("#satellites .list-group-item")
    page.click("#satellite-edit")
    wait_for_dialog(page, "#satellite-dialog")
    page.click("#satellite-instruments-tab")
    page.wait_for_selector("#satellite-instruments.active")
    fill(page, "#instrument-fields", "Mass", "30")
    fill(page, "#instrument-fields", "Power", "40")
    # kept by an instrument of another type
    page.select_option("#instrument-type", "conical")
    close_dialog(page, "#satellite-dialog")
    wait_for_requests(page)
    (instrument,) = page.evaluate("() => tatc.design.satellites[0].system.instruments")
    assert instrument["resources"] == {"mass": 30, "power": 40}
    open_sizing(page)
    fill(page, "#sizing-default-fields", "Instruments' mass", "20")
    fill(page, "#sizing-default-fields", "Design life", "3")
    fill(page, "#sizing-default-fields", "Mass per drag area", "80")
    text = results(page)
    assert "Launch mass of all satellites: 150 kg." in text
