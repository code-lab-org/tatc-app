"""
Browser tests of the inputs of analyses: their validation, and restoring
the inputs of a saved run when running it again.
"""

import json

import pytest

from .helpers import (
    add_sites_and_satellite,
    analysis_error,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    wait_for_requests,
)

pytestmark = pytest.mark.no_globe


def test_invalid_inputs_show_their_errors_without_requests(page):
    requests = []
    page.on(
        "request", lambda r: requests.append(r.url) if "/analyze/" in r.url else None
    )
    add_sites_and_satellite(page)
    open_analysis_tab(page, "coverage")
    set_checked(page, "#sufficiency-enabled")
    set_value(page, "#sufficiency-decorrelation", 0)
    assert analysis_error(page) == "The decorrelation time must be positive."
    set_checked(page, "#sufficiency-enabled", False)
    set_checked(page, "#sample-size-enabled")
    set_value(page, "#sample-size-max", -1)
    assert (
        analysis_error(page) == "The maximum sample size must be positive (or blank)."
    )
    set_checked(page, "#sample-size-enabled", False)

    page.select_option("#analysis-type", "coincidence")
    set_value(page, "#coincidence-min", 1)
    assert (
        analysis_error(page)
        == "The number of platforms at once must be a whole number from 2 to 20."
    )

    page.select_option("#analysis-type", "swaths")
    set_value(page, "#swaths-step", 0)
    assert analysis_error(page) == "The step and segment must be positive."

    page.evaluate(
        "() => { tatc.design.stations.splice(0); tatc.design.targets.splice(0); }"
    )
    page.select_option("#analysis-type", "latency")
    assert analysis_error(page) == "Add at least one ground station or relay."
    page.click("#relay-catalog")
    page.wait_for_selector("#relays .list-group-item")
    set_checked(page, "#crosslinks-enabled")
    set_value(page, "#crosslinks-range", 0)
    assert analysis_error(page) == "The maximum range must be positive (or blank)."
    set_value(page, "#crosslinks-range", "")
    set_value(page, "#latency-processing", -1)
    assert analysis_error(page) == "The ground processing time must not be negative."
    page.select_option("#analysis-type", "access")
    assert analysis_error(page) == "Add at least one target point."
    assert requests == []


def save_run(page) -> str:
    """
    Saves the results as a run (with its default name).

    Returns:
        str: The name of the run.
    """
    page.click("#run-save")
    page.wait_for_selector("#run-saved:visible")
    return page.inner_text("#run-saved").split("“")[1].split("”")[0]


def run_saved_run_again(page, name: str) -> None:
    """
    Runs a saved run again.
    """
    page.click("#runs-open")
    page.wait_for_selector("#runs-dialog.show")
    # the dialog lists the runs it last loaded (of other tests, too) until it
    # loads them again
    wait_for_requests(page)
    page.click(f"#runs-dialog button[aria-label='Run {name} again']")
    page.wait_for_selector("#runs-dialog", state="hidden")
    assert run_analysis(page) == ""


def test_run_again_restores_coverage_inputs(page):
    open_analysis_tab(page, "coverage")
    set_checked(page, "#sufficiency-enabled")
    page.select_option("#sufficiency-decorrelation-unit", "86400")
    set_value(page, "#sufficiency-decorrelation", 2)
    set_value(page, "#sufficiency-sigma", 1.5)
    # (the default instrument has no pixels: sized, without a maximum)
    set_checked(page, "#sample-size-enabled")
    set_checked(page, "#event-response-enabled")
    page.select_option("#event-response-deadline-unit", "60")
    set_value(page, "#event-response-deadline", 45)
    set_checked(page, "#member-value-enabled")
    page.select_option("#member-value-satellites", "systems")
    assert run_analysis(page) == ""
    name = save_run(page)
    # change the inputs, then run the saved run again
    set_checked(page, "#sufficiency-enabled", False)
    set_checked(page, "#sample-size-enabled", False)
    page.select_option("#event-response-deadline-unit", "3600")
    set_checked(page, "#event-response-enabled", False)
    page.select_option("#member-value-satellites", "members")
    set_checked(page, "#member-value-enabled", False)
    set_value(page, "#analysis-duration", 0.5)
    run_saved_run_again(page, name)
    assert page.is_checked("#sufficiency-enabled")
    assert page.input_value("#sufficiency-decorrelation-unit") == "86400"
    assert page.input_value("#sufficiency-decorrelation") == "2"
    assert page.input_value("#sufficiency-sigma") == "1.5"
    assert page.is_checked("#sample-size-enabled")
    assert page.is_checked("#event-response-enabled")
    assert page.input_value("#event-response-deadline-unit") == "60"
    assert page.input_value("#event-response-deadline") == "45"
    assert page.is_checked("#member-value-enabled")
    assert page.input_value("#member-value-satellites") == "systems"
    assert page.input_value("#analysis-duration") == "0.25"


def test_run_again_restores_latency_inputs(page):
    add_sites_and_satellite(page)
    open_analysis_tab(page, "latency")
    set_checked(page, "#crosslinks-enabled")
    page.select_option("#crosslinks-links", "inter-plane")
    inputs = {
        "#crosslinks-altitude": 80,
        "#crosslinks-range": 5000,
        "#crosslinks-time": 20,
        "#crosslinks-buffer": 5,
        "#latency-onboard": 2.5,
        "#latency-processing": 12,
    }
    for selector, value in inputs.items():
        set_value(page, selector, value)
    page.click("#relay-catalog")
    page.wait_for_selector("#relays .list-group-item")
    assert run_analysis(page) == ""
    name = save_run(page)
    # (the run restores its design, with its relay)
    page.click("#relay-delete")
    assert page.locator("#relays .list-group-item").count() == 0
    set_checked(page, "#crosslinks-enabled", False)
    for selector in inputs:
        page.eval_on_selector(selector, "input => { input.value = 1; }")
    run_saved_run_again(page, name)
    assert page.locator("#relays .list-group-item").count() == 1
    assert page.is_checked("#crosslinks-enabled")
    assert page.input_value("#crosslinks-links") == "inter-plane"
    for selector, value in inputs.items():
        assert float(page.input_value(selector)) == value


def test_import_restores_relays(page):
    def import_design(**parts):
        satellites = page.evaluate("() => tatc.design.satellites.map(s => s.system)")
        design = {"satellites": satellites, **parts}
        page.set_input_files(
            "#design-import",
            {
                "name": "design.json",
                "mimeType": "application/json",
                "buffer": json.dumps(design).encode(),
            },
        )
        page.wait_for_function("() => !document.querySelector('#design-import').value")
        return page.evaluate(
            "() => [tatc.design.stations, tatc.design.relays]"
            ".map(items => items.map(item => item.name))"
        )

    add_sites_and_satellite(page)
    open_analysis_tab(page, "latency")
    page.click("#relay-catalog")
    page.wait_for_selector("#relays .list-group-item")
    relay = page.evaluate("() => tatc.design.relays[0]")
    stations = page.evaluate("() => tatc.design.stations.map(s => s.name)")
    # relays without stations, which leave those of the design
    other = {**relay, "name": "Other"}
    assert import_design(relays=[other]) == [stations, ["Other"]]
    # neither leaves both
    assert import_design() == [stations, ["Other"]]
    # stations without relays, as of a design saved before there were any
    station = page.evaluate("() => tatc.design.stations[0]")
    assert import_design(stations=[station]) == [[station["name"]], []]


def test_run_again_restores_data_volumes(page):
    open_analysis_tab(page, "latency")
    page.evaluate("""() => {
        tatc.design.satellites[0].system.communications = {generation: {rate: 1e6}};
        tatc.design.satellites[0].system.resources = {downlink_rate: 1e8};
    }""")
    set_checked(page, "#data-flow-enabled")
    set_value(page, "#data-flow-step", 45)
    set_checked(page, "#crosslinks-enabled")
    assert "crosslinks" in analysis_error(page)
    set_checked(page, "#crosslinks-enabled", False)
    assert run_analysis(page) == ""
    name = save_run(page)
    set_value(page, "#data-flow-step", 30)
    set_checked(page, "#data-flow-enabled", False)
    run_saved_run_again(page, name)
    assert page.is_checked("#data-flow-enabled")
    assert page.input_value("#data-flow-step") == "45"


def test_run_again_restores_swath_inputs(page):
    add_sites_and_satellite(page)
    open_analysis_tab(page, "swaths")
    set_checked(page, "#swaths-region-enabled")
    set_checked(page, "#swaths-coincidence-enabled")
    set_value(page, "#swaths-coincidence-difference", 30)
    set_value(page, "#swaths-segment", 5)
    assert run_analysis(page) == ""
    name = save_run(page)
    set_checked(page, "#swaths-coincidence-enabled", False)
    set_value(page, "#swaths-segment", 9)
    run_saved_run_again(page, name)
    assert page.is_checked("#swaths-region-enabled")
    assert page.is_checked("#swaths-coincidence-enabled")
    assert page.input_value("#swaths-coincidence-difference") == "30"
    assert page.input_value("#swaths-segment") == "5"
