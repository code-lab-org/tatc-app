"""
Browser tests of running each type of analysis and showing its results.
"""

import pytest

from .helpers import (
    add_sites_and_satellite,
    analysis_error,
    open_analysis_tab,
    run_analysis,
    set_checked,
    set_value,
    show_results,
    wait_for_animation,
)

# analysis types, and whether their results have a summary
ANALYSES = [
    ("coverage", True),
    ("coincidence", True),
    ("swaths", False),
    ("latency", True),
    ("access", False),
]


@pytest.mark.parametrize("analysis, summary", ANALYSES)
def test_run_analysis(page, analysis, summary):
    add_sites_and_satellite(page)
    open_analysis_tab(page, analysis)
    assert run_analysis(page) == ""
    # the satellites (and their footprints) are animated
    animation = wait_for_animation(page)
    assert animation["shown"]
    assert animation["entities"]
    shown = show_results(page)
    assert shown["rows"] > 0
    assert bool(shown["summary"]) == summary


def test_swaths_over_region_with_coincidence(page):
    add_sites_and_satellite(page)
    open_analysis_tab(page, "swaths")
    set_checked(page, "#swaths-region-enabled")
    set_checked(page, "#swaths-coincidence-enabled")
    assert run_analysis(page) == ""
    shown = show_results(page)
    assert shown["rows"] > 0
    assert shown["summary"]


def test_coverage_with_sufficiency_and_sample_sizes(page):
    open_analysis_tab(page, "coverage")
    set_checked(page, "#sufficiency-enabled")
    set_checked(page, "#sample-size-enabled")
    assert run_analysis(page) == ""
    assert "Sampling" in show_results(page)["summary"]


@pytest.mark.parametrize("analysis", ["coverage", "coincidence", "latency"])
def test_event_response(page, analysis):
    add_sites_and_satellite(page)
    open_analysis_tab(page, analysis)
    set_checked(page, "#event-response-enabled")
    set_value(page, "#event-response-deadline", -1)
    assert "deadline" in analysis_error(page)
    set_value(page, "#event-response-deadline", 90)
    page.select_option("#event-response-deadline-unit", "60")
    assert run_analysis(page) == ""
    modes = page.eval_on_selector_all(
        f"#{analysis}-mode option", "options => options.map(o => o.value)"
    )
    assert {"response", "max-response", "within-deadline"} <= set(modes)
    page.select_option(f"#{analysis}-mode", "within-deadline")
    summary = show_results(page)["summary"]
    assert "Event response time" in summary
    assert "Within 90 min" in summary


def test_failed_polls_are_retried(page):
    failures = {"left": 2}

    def fail_twice(route):
        if failures["left"] > 0:
            failures["left"] -= 1
            route.fulfill(status=503, json={"detail": "Busy"})
        else:
            route.continue_()

    page.route("**/tasks/*/status", fail_twice)
    open_analysis_tab(page, "coverage")
    assert run_analysis(page) == ""
    assert failures["left"] == 0
    assert show_results(page)["rows"] > 0
