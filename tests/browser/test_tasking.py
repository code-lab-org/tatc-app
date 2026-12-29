"""
Browser tests of tasking: the requests of target points, and the schedule of
their images.
"""

import pytest

from .helpers import (
    analysis_error,
    member_value_rows,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    show_results,
    wait_for_animation,
    wait_for_dialog,
    wait_for_requests,
)

SYSTEM = {
    "type": "walker",
    "name": "Agile",
    "orbit": {
        "type": "circular",
        "mean_altitude": 600000,
        "inclination": 60,
        "epoch": "2026-01-01T00:00:00Z",
    },
    "number_satellites": 4,
    "number_planes": 2,
    "instruments": [{"type": "instrument", "name": "Camera", "field_of_regard": 60}],
}


def set_up(page) -> None:
    """
    Opens the tasking analysis of agile satellites, without targets or stations.
    """
    page.evaluate(
        """(system) => {
            tatc.design.satellites.splice(0);
            tatc.design.targets.splice(0);
            tatc.design.stations.splice(0);
            tatc.renderStations();
            tatc.addSatellites([system]);
        }""",
        SYSTEM,
    )
    wait_for_requests(page)
    open_analysis_tab(page, "tasking", days=0.5)


def add_list(page, text: str) -> None:
    page.click("#target-list-open")
    wait_for_dialog(page, "#target-list-dialog")
    page.fill("#target-list-text", text)
    page.click("#target-list-ok")


@pytest.mark.no_globe
def test_targets(page):
    set_up(page)
    assert "target point" in analysis_error(page)
    add_list(page, "40, 10, 3, Milan, Italy\n95, 0")
    assert "Line 2" in page.inner_text("#target-list-error")
    page.fill("#target-list-text", "40, 10, 3, Milan, Italy\n\n-3.1 ; -60")
    page.click("#target-list-ok")
    page.wait_for_selector("#target-list-dialog", state="hidden")
    targets = "() => tatc.design.targets"
    assert page.evaluate(targets) == [
        {"latitude": 40, "longitude": 10, "priority": 3, "name": "Milan, Italy"},
        {"latitude": -3.1, "longitude": -60},
    ]
    assert "priority 3" in page.inner_text("#targets")
    # edit the second: its window must end after it starts
    page.locator("#targets a").nth(1).dblclick()
    wait_for_dialog(page, "#target-dialog")
    assert page.input_value("#target-longitude") == "-60"
    page.fill("#target-name", "Manaus")
    page.fill("#target-onset", "3")
    page.fill("#target-expires", "2")
    page.click("#target-ok")
    assert "end after" in page.inner_text("#target-error")
    page.fill("#target-expires", "9")
    page.click("#target-ok")
    page.wait_for_selector("#target-dialog", state="hidden")
    assert page.evaluate(targets)[1] == {
        "latitude": -3.1,
        "longitude": -60,
        "name": "Manaus",
        "onset": 3,
        "expires": 9,
    }
    assert "from 3 h until 9 h" in page.inner_text("#targets")
    # requests are inputs of tasking only
    page.select_option("#analysis-type", "access")
    assert "priority" not in page.inner_text("#targets")
    page.click("#target-add")
    wait_for_dialog(page, "#target-dialog")
    assert not page.is_visible("#target-priority")


@pytest.mark.no_globe
def test_panels(page):
    set_up(page)
    assert page.is_visible("#targets")
    assert not page.is_visible("#stations")
    assert not page.is_visible("#region-type")
    page.select_option("#tasking-requests", "grid")
    assert page.is_visible("#region-type")
    assert not page.is_visible("#targets")
    set_checked(page, "#tasking-stations-enabled")
    assert page.is_visible("#stations")
    assert "ground station" in analysis_error(page)
    set_value(page, "#tasking-rate", 0)
    page.select_option("#analysis-type", "access")
    assert page.is_visible("#targets")
    assert not page.is_visible("#stations")
    page.select_option("#analysis-type", "latency")
    assert page.is_visible("#stations")
    page.select_option("#analysis-type", "tasking")
    set_checked(page, "#tasking-stations-enabled", False)
    assert "turn rate" in analysis_error(page)


def test_schedule(page):
    set_up(page)
    add_list(
        page,
        "\n".join(f"{40 + i}, {10 + i}, {1 + i % 2}, Place {i}" for i in range(6))
        + "\n89, 0, 1, Pole",
    )
    page.wait_for_selector("#target-list-dialog", state="hidden")
    page.evaluate("""() => {
        tatc.design.stations.push({name: "GS", latitude: 60, longitude: 20,
                              min_elevation_angle: 5, min_access_time: 0});
        tatc.renderStations();
    }""")
    set_checked(page, "#tasking-stations-enabled")
    set_value(page, "#tasking-command-delay", 5)
    assert run_analysis(page) == ""
    animation = wait_for_animation(page)
    assert animation["shown"]
    assert len(animation["entities"]) == 4
    assert page.is_visible("#tasking-legend")
    assert page.is_visible("#tasking-legend-stations")
    # (the sites being edited would hide the colors of requests)
    assert not page.evaluate("""async () => {
            const url = new URL("sites.js", document.baseURI).href;
            return (await import(url)).siteSource.show;
        }""")
    shown = show_results(page)
    assert shown["rows"] == 7
    for text in ("Requests imaged", "1 out of reach", "Images delivered", "Schedule"):
        assert text in shown["summary"]
    # the schedule reads with the arrow keys, and jumps to an image
    page.click("#analysis-data")
    wait_for_dialog(page, "#results-dialog")
    chart = page.locator(".summary-schedule rect[tabindex]")
    chart.focus()
    chart.press("ArrowRight")
    tooltip = page.locator(".summary-schedule .summary-tooltip")
    assert "Place" in tooltip.inner_text()
    assert "from nadir" in tooltip.inner_text()
    chart.press("Enter")
    page.wait_for_selector("#results-dialog", state="hidden")
    # another analysis hides the results
    page.select_option("#analysis-type", "access")
    assert not page.is_visible("#tasking-legend")


@pytest.mark.no_globe
def test_member_value(page):
    set_up(page)
    add_list(
        page,
        "\n".join(f"{40 + i}, {10 + i}, {1 + i % 2}, Place {i}" for i in range(6))
        + "\n89, 0, 1, Pole",
    )
    page.wait_for_selector("#target-list-dialog", state="hidden")
    page.evaluate("""() => {
        tatc.design.stations.push({name: "GS", latitude: 60, longitude: 20,
                              min_elevation_angle: 5, min_access_time: 0});
        tatc.renderStations();
    }""")
    set_checked(page, "#tasking-stations-enabled")
    set_checked(page, "#member-value-enabled")
    page.select_option("#member-value-satellites", "systems")
    assert "ground station" in page.inner_text("#member-value-options")
    assert run_analysis(page) == ""
    page.click("#analysis-data")
    wait_for_dialog(page, "#results-dialog")
    rows = member_value_rows(page)
    # (the unreachable request has the lowest priority)
    assert rows[0][2:4] == ["Priority imaged", "Requests imaged"]
    assert rows[1][3] == "85.7%"
    assert sorted(row[:2] for row in rows[2:]) == [
        ["Agile", "Constellation of 4"],
        ["GS", "Ground station"],
    ]
    # nothing is imaged without the only satellites, or the only station
    for row in rows[2:]:
        assert row[3] == "\u221285.7 pts"
        assert row[-1] == "none left"
    with page.expect_download() as download:
        page.click("text=Member value CSV")
    lines = download.value.path().read_text("utf-8").splitlines()
    assert lines[0].startswith("without,kind,satellites,priority_share,imaged,")
    assert len(lines) == len(rows)


@pytest.mark.no_globe
def test_run_again(page):
    set_up(page)
    add_list(page, "40, 10, 3, Milan\n41, 11")
    page.wait_for_selector("#target-list-dialog", state="hidden")
    set_value(page, "#tasking-rate", 2)
    set_value(page, "#tasking-max-images", 5)
    page.select_option("#tasking-order", "flexibility")
    set_checked(page, "#member-value-enabled")
    assert run_analysis(page) == ""
    page.click("#run-save")
    page.wait_for_selector("#run-saved:visible")
    set_value(page, "#tasking-rate", 1)
    set_value(page, "#tasking-max-images", "")
    set_checked(page, "#member-value-enabled", False)
    page.select_option("#tasking-requests", "grid")
    page.on("dialog", lambda dialog: dialog.accept())
    page.click("#runs-open")
    wait_for_dialog(page, "#runs-dialog")
    assert "Requests imaged" in page.inner_text("#runs-dialog")
    page.locator("#runs-list button[aria-label^=Run]").first.click()
    page.wait_for_selector("#runs-dialog", state="hidden")
    page.wait_for_function("document.querySelector('#tasking-rate').value == '2'")
    assert page.input_value("#tasking-max-images") == "5"
    assert page.input_value("#tasking-order") == "flexibility"
    assert page.input_value("#tasking-requests") == "targets"
    assert page.is_checked("#member-value-enabled")
