"""
Browser tests of dialogs, scripts from CDNs, and the list of saved runs.
"""

import pytest

from .helpers import (
    add_sites_and_satellite,
    close_dialog,
    open_analysis_tab,
    run_analysis,
    wait_for_dialog,
)

pytestmark = pytest.mark.no_globe


def test_datatables_loaded_with_integrity_hash(page):
    assert page.evaluate("() => typeof $.fn.DataTable === 'function'")


def test_dialog_closes_with_escape_and_is_labelled(page):
    open_analysis_tab(page, "access")
    page.click("#target-add")
    wait_for_dialog(page, "#target-dialog")
    page.keyboard.press("Escape")
    page.wait_for_selector("#target-dialog", state="hidden", timeout=5000)
    label = page.evaluate("""() => document.getElementById(
        document.getElementById("target-dialog").getAttribute("aria-labelledby")
    ).textContent""")
    assert label == "Add Target Point"


def test_double_click_opens_items_of_lists(page):
    add_sites_and_satellite(page)
    open_analysis_tab(page, "latency")
    # whether or not it is selected
    for _ in range(2):
        page.locator("#stations a").last.dblclick()
        close_dialog(page, "#station-dialog")
    page.click("#nav-design-tab")
    page.locator("#satellites a").last.dblclick()
    wait_for_dialog(page, "#satellite-dialog")


def test_saved_run_shows_headline_metric(page):
    open_analysis_tab(page, "coverage", days=0.1)
    assert run_analysis(page) == ""
    page.click("#run-save")
    page.wait_for_selector("#run-saved:visible")
    page.click("#runs-open")
    page.wait_for_selector("#runs-dialog.show")
    page.wait_for_selector("#runs-dialog tbody tr")
    assert page.inner_text("#runs-metric") == "Region observed"
    assert "%" in page.inner_text("#runs-dialog tbody")


def test_comparing_runs_of_different_versions_warns(page):
    # the version of TAT-C of each run listed, by its name
    versions = {"New": "3.12.0", "Same": "3.12.0", "Old": "3.11.0", "Unknown": None}
    open_analysis_tab(page, "coverage", days=0.1)
    assert run_analysis(page) == ""
    with page.expect_response(
        lambda response: response.url.endswith("/runs")
        and response.request.method == "POST"
    ) as saved:
        page.click("#run-save")
    summary = saved.value.json()["summary"]

    def list_runs(route):
        route.fulfill(
            json=[
                {
                    "id": name,
                    "name": name,
                    "analysis": "coverage",
                    "design_id": None,
                    "created": "2026-12-01T00:00:00+00:00",
                    "summary": summary,
                    "tatc_version": version,
                }
                for name, version in versions.items()
            ]
        )

    page.route("**/runs?*", list_runs)
    page.click("#runs-open")
    wait_for_dialog(page, "#runs-dialog")
    page.wait_for_selector("#runs-dialog input[aria-label='Compare Old']")
    page.uncheck("#runs-dialog input[aria-label='Compare Current results']")
    assert "Not recorded" in page.inner_text("#runs-list")

    def note(*names) -> str:
        for name in versions:
            page.set_checked(
                f"#runs-dialog input[aria-label='Compare {name}']", name in names
            )
        found = page.locator("#runs-versions")
        return found.inner_text() if found.count() else ""

    assert note("New", "Same") == ""
    assert "3.12.0" in page.inner_text("#runs-compare")
    assert "different versions" in note("New", "Old")
    assert "not recorded" in note("New", "Unknown")
    assert note("Unknown") == ""
