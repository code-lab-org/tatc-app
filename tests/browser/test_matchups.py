"""
Browser tests of matchups: the networks of the catalog, and the aircraft and
radars of the design, and when satellites match them.
"""

import pytest

from .helpers import (
    analysis_error,
    close_dialog,
    member_value_rows,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    wait_for_animation,
    wait_for_dialog,
    wait_for_requests,
)

SYSTEM = {
    "type": "walker",
    "name": "Wide",
    "orbit": {
        "type": "circular",
        "mean_altitude": 600000,
        "inclination": 60,
        "epoch": "2026-01-01T00:00:00Z",
    },
    "number_satellites": 4,
    "number_planes": 2,
    "instruments": [{"type": "instrument", "name": "Imager", "field_of_regard": 100}],
}


def set_up(page) -> None:
    """
    Opens the matchup analysis of satellites, without target points.
    """
    page.evaluate(
        """(system) => {
            tatc.design.satellites.splice(0);
            tatc.design.targets.splice(0);
            tatc.addSatellites([system]);
        }""",
        SYSTEM,
    )
    wait_for_requests(page)
    open_analysis_tab(page, "matchups", days=1)
    page.wait_for_selector("#matchups-network-nexrad")


def edit_platform(page, button: str, fields: dict) -> None:
    """
    Adds an aircraft or radar, and sets the fields of its dialog.
    """
    page.click(button)
    wait_for_dialog(page, "#platform-dialog")
    for label, value in fields.items():
        field = page.locator("#platform-dialog-fields").get_by_label(label)
        field.fill(value)
        field.blur()
    close_dialog(page, "#platform-dialog")


@pytest.mark.no_globe
def test_panels(page):
    set_up(page)
    assert "Check a network" in analysis_error(page)
    for hidden in ("#region-type", "#targets", "#matchups-radar-height"):
        assert not page.is_visible(hidden)
    # networks, of the whole world or of a region
    set_checked(page, "#matchups-network-nexrad")
    assert page.is_visible("#matchups-radar-height")
    set_checked(page, "#matchups-region-enabled")
    assert page.is_visible("#region-type")
    assert not page.is_visible("#region-generate")
    set_checked(page, "#matchups-network-nexrad", False)
    assert not page.is_visible("#region-type")
    set_checked(page, "#matchups-targets-enabled")
    assert page.is_visible("#targets")
    assert "target point" in analysis_error(page)
    # the lists of other analyses are as they were
    page.select_option("#analysis-type", "tasking")
    assert page.is_visible("#targets")
    page.select_option("#analysis-type", "coverage")
    assert page.is_visible("#region-generate")


@pytest.mark.no_globe
def test_platforms(page):
    set_up(page)
    edit_platform(
        page,
        "#aircraft-add",
        {
            "Name": "ER-2",
            "Waypoints (latitude, longitude; one a line)": "34, -118\n36, -97",
            "Ground speed": "720",
        },
    )
    edit_platform(page, "#radar-add", {"Max. range": "230"})
    aircraft, radar = page.evaluate("() => tatc.design.platforms")
    assert aircraft["type"] == "aircraft"
    assert aircraft["name"] == "ER-2"
    assert aircraft["waypoints"] == [
        {"latitude": 34, "longitude": -118},
        {"latitude": 36, "longitude": -97},
    ]
    assert abs(aircraft["ground_speed"] - 200) < 1e-6
    assert radar["max_range"] == 230000
    assert "2 waypoints" in page.inner_text("#platforms")
    assert page.is_visible("#matchups-difference")
    # they are part of the design
    page.reload()
    page.wait_for_function("() => tatc.design.platforms.length == 2")
    open_analysis_tab(page, "matchups", days=1)
    page.locator("#platforms a").first.dblclick()
    wait_for_dialog(page, "#platform-dialog")
    assert page.inner_text("#platform-dialog-title") == "Edit Aircraft"
    close_dialog(page, "#platform-dialog")
    page.click("#platform-delete")
    assert page.evaluate("() => tatc.design.platforms.length") == 1


def test_results(page):
    set_up(page)
    set_checked(page, "#matchups-network-uscrn")
    set_checked(page, "#matchups-network-nexrad")
    set_checked(page, "#matchups-region-enabled")
    page.select_option("#region-type", "latlon")
    page.evaluate("""() => {
        $("#region-latitude-min").val(33); $("#region-latitude-max").val(37);
        $("#region-longitude-min").val(-103); $("#region-longitude-max").val(-94);
    }""")
    edit_platform(page, "#aircraft-add", {"Name": "ER-2"})
    set_value(page, "#matchups-difference", 180)
    assert run_analysis(page) == ""
    wait_for_animation(page)
    assert page.is_visible("#matchups-mode")
    labels = page.locator("#matchups-mode option").all_inner_texts()
    assert len(labels) == 4
    for value in ("since", "interval", "final-matchups"):
        page.select_option("#matchups-mode", value)
    page.click("#analysis-data")
    wait_for_dialog(page, "#results-dialog")
    summary = page.inner_text("#results-summary")
    for text in (
        "Sites matched",
        "Radars matched",
        "Matchups with aircraft",
        "U.S. Climate Reference Network",
        "NEXRAD",
        "ER-2",
    ):
        assert text.lower() in summary.lower()
    buttons = page.locator(".results-extra").all_inner_texts()
    assert [text.strip() for text in buttons][:1] == ["Matchups CSV"]
    assert page.locator("#results-table tbody tr").count() > 5
    page.locator("#results-table tbody tr").first.click()
    page.wait_for_selector("#results-dialog", state="hidden")


@pytest.mark.no_globe
def test_member_value(page):
    set_up(page)
    page.evaluate("""() => {
        tatc.design.targets.push({latitude: 40, longitude: 10, name: "Place"});
    }""")
    set_checked(page, "#matchups-targets-enabled")
    edit_platform(page, "#radar-add", {})
    set_checked(page, "#member-value-enabled")
    assert run_analysis(page) == ""
    page.click("#analysis-data")
    wait_for_dialog(page, "#results-dialog")
    rows = member_value_rows(page)
    # (there are no aircraft)
    assert rows[0] == [
        "Without",
        "Kind",
        "Sites matched",
        "Radars matched",
        "Matchups of each site per day",
        "Matchups of each radar per day",
        "Mean time between matchups of a site",
    ]
    assert rows[1][:4] == ["Whole design", "", "100%", "100%"]
    names = page.evaluate(
        "() => tatc.design.satellites[0].validation.members.map(m => m.name)"
    )
    assert {row[0] for row in rows[2:]} == set(names)
    # each satellite takes its own matchups with it, although others match too
    for row in rows[2:]:
        assert row[1:4] == ["Satellite", "0", "0"]
        assert row[4].startswith("\u2212")
    with page.expect_download() as download:
        page.click("text=Member value CSV")
    lines = download.value.path().read_text("utf-8").splitlines()
    assert lines[0].endswith(
        ",site_matchups_per_day,radar_matchups_per_day,site_interval_s"
    )
    assert len(lines) == len(rows)


@pytest.mark.no_globe
def test_run_again(page):
    set_up(page)
    set_checked(page, "#matchups-network-tao")
    edit_platform(page, "#radar-add", {})
    set_value(page, "#matchups-radar-height", 5)
    assert run_analysis(page) == ""
    page.once("dialog", lambda dialog: dialog.accept("Buoys"))
    page.click("#run-save")
    page.wait_for_selector("#run-saved:visible")
    set_checked(page, "#matchups-network-tao", False)
    set_value(page, "#matchups-radar-height", 3)
    page.click("#runs-open")
    wait_for_dialog(page, "#runs-dialog")
    page.wait_for_selector("#runs-dialog tbody tr")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#runs-dialog button[title*='again' i]").first.click()
    page.wait_for_selector("#runs-dialog", state="hidden")
    page.wait_for_function("() => $('#matchups-network-tao').is(':checked')")
    assert page.input_value("#matchups-radar-height") == "5"
