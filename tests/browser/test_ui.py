"""
Browser tests that open each dialog and panel of the app, so that every
module's handlers run at least once (the `page` fixture fails a test on any
script error, such as a missing import).
"""

import pytest
import tatc

import tatc_app

from .helpers import (
    close_dialog,
    open_analysis_tab,
    run_analysis,
    set_checked,
    show_results,
    wait_for_dialog,
    wait_for_requests,
)


def open_dialog(page, opener: str, dialog: str) -> None:
    page.click(opener)
    wait_for_dialog(page, dialog)


@pytest.mark.no_globe
def test_versions(page):
    page.wait_for_function("() => document.querySelector('#tatc-version').textContent")
    assert page.text_content("#app-version") == tatc_app.__version__
    assert page.text_content("#tatc-version") == tatc.__version__


@pytest.mark.no_globe
def test_satellite_editor_and_catalogs(page):
    page.click("#nav-design-tab")
    page.locator("#satellites .list-group-item").first.click()
    open_dialog(page, "#satellite-edit", "#satellite-dialog")
    for tab in ("orbit", "json", "instruments"):
        page.click(f"#satellite-{tab}-tab")
        page.wait_for_selector(f"#satellite-{tab}.show")
    page.click("#instrument-add")
    page.click("#satellite-validate")
    wait_for_requests(page)
    open_dialog(page, "#instrument-catalog-open", "#instrument-catalog-dialog")
    page.wait_for_selector("#instrument-catalog-dialog :is(li, option, tr)")
    close_dialog(page, "#instrument-catalog-dialog")
    # (searching CelesTrak is left out: the server would query celestrak.org)
    page.click("#satellite-orbit-tab")
    page.wait_for_selector("#satellite-orbit.show")
    # (CelesTrak elements are TLE or OMM)
    page.select_option("#orbit-type", "tle")
    open_dialog(page, "#query-celestrak", "#celestrak-dialog")
    close_dialog(page, "#celestrak-dialog")
    close_dialog(page, "#satellite-dialog")
    open_dialog(page, "#catalog-open", "#catalog-dialog")
    page.wait_for_selector("#catalog-dialog :is(li, option, tr)")
    close_dialog(page, "#catalog-dialog")


@pytest.mark.no_globe
def test_copy_and_delete_satellite(page):
    page.click("#nav-design-tab")
    count = page.locator("#satellites .list-group-item").count()
    page.locator("#satellites .list-group-item").first.click()
    page.click("#satellite-copy")
    page.wait_for_function(
        f"document.querySelectorAll('#satellites .list-group-item').length == {count + 1}"
    )
    page.click("#satellite-delete")
    page.wait_for_function(
        f"document.querySelectorAll('#satellites .list-group-item').length == {count}"
    )


def test_orbit_preview_and_design_export(page):
    page.click("#nav-design-tab")
    page.wait_for_function("!document.querySelector('#orbit-data').disabled")
    page.click("#orbit-data")
    page.wait_for_selector("#results-dialog.show")
    page.wait_for_selector("#results-table tbody tr")
    close_dialog(page, "#results-dialog")
    with page.expect_download() as download:
        page.click("#design-export")
    assert download.value.suggested_filename.endswith(".json")


def test_display_options(page):
    page.click("#nav-design-tab")
    for checkbox in ("#display-path", "#display-footprint", "#display-lighting"):
        set_checked(page, checkbox, not page.is_checked(checkbox))
    page.select_option("#display-observer", "inertial")
    page.select_option("#display-observer", "fixed")
    page.click("#layer-filter-all")
    page.click("#display-collapse")


@pytest.mark.no_globe
def test_station_catalog(page):
    open_analysis_tab(page, "latency")
    names = "() => tatc.design.stations.map(s => s.name)"
    before = page.evaluate(names)
    open_dialog(page, "#station-catalog-open", "#station-catalog-dialog")
    page.wait_for_selector("#station-catalog-stations input")
    page.select_option("#station-catalog-networks", "noaa_ground_stations")
    page.select_option("#station-catalog-groups", "poes")
    assert page.locator("#station-catalog-stations input").count() == 2
    page.click("#station-catalog-all")
    assert page.is_disabled("#station-catalog-add")
    page.click("#station-catalog-all")
    page.fill("#station-catalog-elevation", "")
    page.click("#station-catalog-add")
    assert "minimum elevation" in page.inner_text("#station-catalog-status")
    page.fill("#station-catalog-elevation", "10")
    page.click("#station-catalog-add")
    assert "Added 2 stations" in page.inner_text("#station-catalog-status")
    added = page.evaluate("() => tatc.design.stations.slice(-2)")
    assert page.evaluate(names)[:-2] == before
    assert [station["min_elevation_angle"] for station in added] == [10, 10]
    assert all(station["elevation"] for station in added)
    # stations of the design are not added again, unless they are replaced
    page.click("#station-catalog-add")
    assert "2 stations already" in page.inner_text("#station-catalog-status")
    assert len(page.evaluate(names)) == len(before) + 2
    page.check("#station-catalog-replace")
    page.click("#station-catalog-add")
    assert page.evaluate(names) == [station["name"] for station in added]
    close_dialog(page, "#station-catalog-dialog")
    assert page.locator("#stations .list-group-item").count() == 2
    # the results list the contacts of each station
    assert run_analysis(page) == ""
    summary = show_results(page)["summary"]
    assert "Ground station contacts" in summary
    assert all(station["name"] in summary for station in added)


@pytest.mark.no_globe
def test_data_of_satellites_and_antennas(page):
    system = "() => tatc.design.satellites[0].system"

    def field(label):
        return page.locator("#data-fields").get_by_label(label)

    def fill(label, value):
        field(label).fill(value)
        field(label).dispatch_event("change")

    def commit():
        close_dialog(page, "#satellite-dialog")
        wait_for_requests(page)
        assert page.evaluate("() => tatc.design.satellites[0].validation.status") == (
            "valid"
        )
        return page.evaluate(system)

    def reopen():
        page.click("#satellite-edit")
        wait_for_dialog(page, "#satellite-dialog")
        page.click("#satellite-data-tab")
        page.wait_for_selector("#satellite-data.active")

    page.click("#nav-design-tab")
    page.click("#satellites .list-group-item")
    reopen()
    assert field("Downlink band").count() == 0
    fill("Data rate", "20")
    fill("Duty cycle", "50")
    fill("Storage", "100")
    fill("Downlink rate", "150")
    field("Downlink band").select_option(label="Ka-band")
    fill("Rate to relays", "25")
    fill("Downlink rate", "-1")
    assert "must be positive" in page.inner_text("#data-fields")
    fill("Downlink rate", "300")
    edited = commit()
    radio = {"type": "radio", "band": "Ka"}
    assert edited["communications"] == {
        "generation": {"rate": 20e6, "duty_cycle": 0.5},
        "transmitters": [
            {**radio, "link": "downlink", "max_data_rate": 300e6},
            {**radio, "link": "crosslink", "max_data_rate": 25e6},
        ],
    }
    assert edited["resources"] == {"storage": 800e9}
    # blank inputs remove them
    reopen()
    assert field("Downlink rate").input_value() == "300"
    fill("Rate to relays", "")
    fill("Storage", "")
    edited = commit()
    assert len(edited["communications"]["transmitters"]) == 1
    assert edited["resources"] == {}
    # the antennas of a station, without a limit if blank
    open_analysis_tab(page, "latency")
    page.click("#stations .list-group-item")
    station = "() => tatc.design.stations[0].communications"
    for value, expected in (("2", {"antennas": 2}), ("", None)):
        page.click("#station-edit")
        wait_for_dialog(page, "#station-dialog")
        antennas = page.locator("#station-fields").get_by_label("Antennas")
        antennas.fill(value)
        antennas.dispatch_event("change")
        close_dialog(page, "#station-dialog")
        assert page.evaluate(station) == expected


def test_relays_and_crosslinks(page):
    open_analysis_tab(page, "latency")
    relays = "() => tatc.design.relays"
    # relays of the catalog are added once
    page.click("#relay-catalog")
    page.wait_for_selector("#relays .list-group-item")
    assert "Added TDRS" in page.inner_text("#relay-status")
    (tdrs,) = page.evaluate(relays)
    page.click("#relay-catalog")
    wait_for_requests(page)
    assert "already" in page.inner_text("#relay-status")
    assert page.evaluate(relays) == [tdrs]
    # a relay is edited by the longitudes of its satellites
    page.click("#relay-add")
    wait_for_dialog(page, "#relay-dialog")
    longitudes = page.get_by_label("Longitudes")
    longitudes.fill("200")
    longitudes.dispatch_event("change")
    assert "Longitudes are from -180 to 180" in page.inner_text("#relay-fields")
    longitudes.fill("-30, 90")
    longitudes.dispatch_event("change")
    name = page.locator("#relay-fields").get_by_label("Name", exact=True)
    name.fill("Pair")
    name.dispatch_event("change")
    close_dialog(page, "#relay-dialog")
    relay = page.evaluate(relays)[1]
    assert relay["name"] == "Pair"
    assert [s["name"] for s in relay["satellites"]] == ["Pair (-30°)", "Pair (90°)"]
    assert [s["orbit"]["longitude"] for s in relay["satellites"]] == [-30, 90]
    # relays are kept with the design
    page.reload()
    page.wait_for_function("window.tatc && tatc.design.relays.length == 2")
    open_analysis_tab(page, "latency")
    page.select_option("#latency-contact", "immediate")
    set_checked(page, "#crosslinks-enabled")
    assert run_analysis(page) == ""
    summary = show_results(page)["summary"]
    assert "Relay contacts" in summary
    assert "Through relays" in summary
    # (the design has one satellite)
    assert "no satellites have a crosslink" in summary


@pytest.mark.no_globe
def test_station_and_region_dialogs(page):
    open_analysis_tab(page, "latency")
    page.click("#station-add")
    close_dialog(page, "#station-dialog")
    page.locator("#stations .list-group-item").first.click()
    page.click("#station-delete")
    open_analysis_tab(page, "coverage")
    page.wait_for_timeout(600)
    open_dialog(page, "#region-edit", "#region-dialog")
    page.select_option("#region-type", "latitude")
    close_dialog(page, "#region-dialog")
    set_checked(page, "#sufficiency-enabled")
