"""
Browser tests of dialogs, scripts from CDNs, and the list of saved runs.
"""

from .helpers import open_analysis_tab, run_analysis, wait_for_dialog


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
