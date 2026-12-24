"""
Browser tests that open each dialog and panel of the app, so that every
module's handlers run at least once (the `page` fixture fails a test on any
script error, such as a missing import).
"""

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
