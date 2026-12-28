"""
Browser tests of design sweeps: the parameters and costs of the Analysis tab,
and the chart and table of the designs.
"""

import json
import random

import pandas as pd
import pytest
from tatc.tradespace import pareto_front

from .helpers import (
    ANALYSIS_TIMEOUT,
    close_dialog,
    set_checked,
    set_value,
    wait_for_dialog,
    wait_for_requests,
)

pytestmark = pytest.mark.no_globe

FLEET = {
    "type": "walker",
    "name": "Fleet",
    "configuration": "delta",
    "number_satellites": 4,
    "number_planes": 2,
    "relative_spacing": 0,
    "orbit": {
        "type": "circular",
        "mean_altitude": 600e3,
        "inclination": 60,
        "epoch": "2026-01-01T00:00:00Z",
    },
    "instruments": [
        {"type": "instrument", "name": "Camera", "field_of_regard": 100},
        {"type": "instrument", "name": "Sounder", "field_of_regard": 60},
    ],
    "resources": {
        "dry_mass": 100,
        "design_life": 5,
        "drag_area": 0.5,
        "specific_impulse": 220,
    },
}


def open_sweep(page) -> None:
    """
    Opens the inputs of a sweep of a design of one constellation.
    """
    page.evaluate(
        """(system) => {
            tatc.design.satellites.length = 0;
            tatc.addSatellites([system]);
        }""",
        FLEET,
    )
    wait_for_requests(page)
    page.click("#nav-analysis-tab")
    page.select_option("#analysis-type", "sweep")
    set_value(page, "#analysis-duration", 0.5)


def add_parameter(page, path: str, values: str) -> None:
    """
    Adds a parameter of the constellation, with its values.
    """
    page.click("#sweep-add")
    page.locator("#sweep-parameters select").last.select_option(
        json.dumps(["Fleet", path], separators=(",", ":"))
    )
    page.locator("#sweep-parameters input").last.fill(values)


def run_sweep(page) -> dict:
    """
    Runs the sweep, and gets its request once its results show.
    """
    with page.expect_request("**/analyze/sweep") as request:
        page.click("#analysis-run")
    page.wait_for_selector("#results-dialog.show", timeout=ANALYSIS_TIMEOUT)
    wait_for_dialog(page, "#results-dialog")
    return request.value.post_data_json


def test_sweep(page):
    open_sweep(page)
    # (its results have no animation)
    assert not page.is_visible("#analysis-animate")
    add_parameter(page, "number_satellites", "2, 4")
    add_parameter(page, "orbit.mean_altitude", "500, 700")
    assert page.inner_text("#sweep-count") == "4 designs"
    set_checked(page, "#sweep-costs-enabled")
    for label, value in (("Development", "50"), ("First unit", "10"), ("Launch", "20")):
        field = page.locator("#sweep-costs").get_by_label(label).first
        field.fill(value)
        field.blur()
    request = run_sweep(page)
    assert request["parameters"] == [
        {"system": 0, "path": "number_satellites", "values": [2, 4]},
        {"system": 0, "path": "orbit.mean_altitude", "values": [500e3, 700e3]},
    ]
    assert request["costs"] == {
        "mission_years": 5,
        "development": 50,
        "first_unit": 10,
        "per_launch": 20,
    }
    rows = page.locator("#results-table tbody tr")
    assert rows.count() == 4
    header = page.locator("#results-table thead").inner_text()
    assert "Altitude (km)" in header and "Cost" in header
    assert rows.nth(3).locator("td").all_inner_texts()[:4] == ["4", "4", "700", "130"]
    # the chart compares two metrics, read with the keys
    assert page.input_value("#sweep-x") == "cost"
    assert page.input_value("#sweep-y") == "revisit"
    assert page.locator("#results-summary svg[role=img] .summary-dot").count() == 4
    page.select_option("#sweep-y", "satellites")
    plot = page.locator("#results-summary svg[role=img] rect")
    plot.focus()
    page.keyboard.press("ArrowRight")
    tooltip = page.inner_text("#results-summary .summary-tooltip")
    assert "Satellites 2" in tooltip and "Cost 110" in tooltip
    with page.expect_download() as download:
        page.locator(".results-extra", has_text="Costs CSV").click()
    with open(download.value.path(), encoding="utf-8") as file:
        assert file.read().splitlines()[1] == "1,50,20,40,0,110,2,2"
    # a design of the table replaces the current design
    rows.nth(3).locator("td").first.click()
    page.wait_for_selector("#results-dialog", state="hidden")
    wait_for_requests(page)
    system = page.evaluate("() => tatc.design.satellites[0].system")
    assert system["number_satellites"] == 4
    assert system["orbit"]["mean_altitude"] == 700e3
    # a saved sweep keeps its request and shows its designs
    with page.expect_response("**/runs") as response:
        page.click("#run-save")
    saved = response.value.json()
    assert saved["request"]["satellites"][0]["orbit"]["mean_altitude"] == 600e3
    page.click("#runs-open")
    wait_for_dialog(page, "#runs-dialog")
    wait_for_requests(page)
    page.locator("#runs-list button[title^='Show the designs']").first.click()
    wait_for_dialog(page, "#results-dialog")
    assert rows.count() == 4
    close_dialog(page, "#results-dialog")


def test_sweep_without_points(page):
    # a country smaller than the distance between points has none, so designs
    # have a size but no metrics of their coverage
    open_sweep(page)
    page.wait_for_function(
        "document.querySelectorAll('#region-countries option').length > 100"
    )
    page.select_option("#region-type", "LUX")
    add_parameter(page, "orbit.mean_altitude", "500, 700")
    run_sweep(page)
    assert page.locator("#results-table tbody tr").count() == 2
    assert page.input_value("#sweep-x") == "satellites"
    assert page.input_value("#sweep-y") == "launch_mass"


def test_sweep_inputs(page):
    open_sweep(page)

    def run_error() -> str:
        page.click("#analysis-run")
        return page.inner_text("#analysis-error")

    assert "Add a parameter" in run_error()
    add_parameter(page, "instruments.1.field_of_regard", "40, x")
    assert "Not a number: x" in run_error()
    values = page.locator("#sweep-parameters input").first
    values.fill("40, 40")
    assert "repeat" in run_error()
    values.fill("")
    assert "Enter values" in run_error()
    add_parameter(page, "number_planes", "1.5")
    values.fill("40, 50")
    assert "Not a whole number" in run_error()
    # the constellation that varies is analyzed as a whole
    page.locator("#sweep-parameters input").nth(1).fill("1, 2")
    page.locator("#layer-filter-list").get_by_label("Camera").uncheck()
    assert "Check every instrument" in run_error()
    page.locator("#layer-filter-list").get_by_label("Fleet", exact=True).uncheck()
    assert "at least one satellite" in run_error()
    # parameters follow the design
    page.evaluate("""() => {
            const system = _.cloneDeep(tatc.design.satellites[0].system);
            tatc.design.satellites.length = 0;
            tatc.addSatellites([_.assign(system, { type: "satellite" })]);
        }""")
    wait_for_requests(page)
    assert page.locator("#sweep-parameters select").count() == 1


def test_sweep_ranges(page):
    open_sweep(page)
    assert "start:end:step" in page.inner_text("#sweep-parameters-help")
    add_parameter(page, "orbit.mean_altitude", "400:800:50")
    values = page.locator("#sweep-parameters input").first
    count = page.locator("#sweep-count")
    assert count.inner_text() == "9 designs"
    # ranges mix with values, and stop before an end that is not on a step
    values.fill("350, 400 : 470 : 25; 900")
    assert count.inner_text() == "5 designs"
    add_parameter(page, "number_satellites", "2:4:2")
    assert count.inner_text() == "10 designs"

    def run_error() -> str:
        page.click("#analysis-run")
        return page.inner_text("#analysis-error")

    for text, error in (
        ("400:800", "Not a range"),
        ("400::50", "Not a range"),
        ("400:x:50", "Not a range"),
        ("800:400:50", "goes up"),
        ("400:800:0", "goes up"),
        ("0:1000000000:1", "Too many values"),
        ("400:500:50, 450", "repeat"),
    ):
        values.fill(text)
        assert error in run_error(), text
        assert count.inner_text() == ""
    values.fill("400")
    page.locator("#sweep-parameters input").nth(1).fill("1:2:0.5")
    assert "Not a whole number" in run_error()
    # the request has every value, in SI units
    page.locator("#sweep-parameters input").nth(1).fill("4")
    values.fill("500.1:500.3:0.1")
    with page.expect_request("**/analyze/sweep") as request:
        page.click("#analysis-run")
    parameters = request.value.post_data_json["parameters"]
    assert parameters[0]["values"] == [500100, 500200, 500300]
    page.wait_for_selector("#results-dialog.show", timeout=ANALYSIS_TIMEOUT)
    wait_for_dialog(page, "#results-dialog")
    close_dialog(page, "#results-dialog")


def test_sweep_menus_are_dark(page):
    # Bootstrap's custom selects look like the other menus of a dark panel
    open_sweep(page)
    page.click("#sweep-add")
    page.locator("#sweep-parameters input").focus()

    def colors(selector: str) -> list:
        return page.evaluate(
            """(selector) => {
                const style = getComputedStyle(document.querySelector(selector));
                return [style.color, style.backgroundColor, style.borderTopColor];
            }""",
            selector,
        )

    expected = colors("#analysis-type")
    # (their colors change gradually, once they lose the focus)
    page.wait_for_function(
        """(color) => getComputedStyle(
            document.querySelector("#sweep-parameters select")
        ).borderTopColor === color""",
        arg=expected[2],
    )
    assert colors("#sweep-parameters select") == expected
    assert colors("#event-response-deadline-unit") == expected


def test_pareto_front(page):
    # the front of the chart is that of the TAT-C library
    generator = random.Random(1)
    marks = [
        {
            # (with ties)
            "x": generator.randint(0, 12),
            "y": generator.randint(0, 12),
            "broken": generator.random() < 0.2,
            "index": i,
        }
        for i in range(80)
    ]
    table = pd.DataFrame(marks)
    feasible = table[~table["broken"]]
    for less_x, less_y in ((True, True), (True, False), (False, True)):
        found = page.evaluate(
            "([marks, x, y]) => _.map(tatc.findFront(marks, x, y), 'index')",
            [marks, less_x, less_y],
        )
        expected = pareto_front(
            feasible,
            {"x": "min" if less_x else "max", "y": "min" if less_y else "max"},
        )
        assert found == list(feasible["index"][expected])
