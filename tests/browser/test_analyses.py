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
    wait_for_dialog,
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


@pytest.mark.parametrize("analysis", ["coverage", "coincidence", "latency"])
def test_member_value(page, analysis):
    add_sites_and_satellite(page)
    open_analysis_tab(page, analysis)
    # (leaving one ground station)
    page.evaluate("() => { tatc.design.stations.splice(0, 3); tatc.renderStations(); }")
    assert not page.is_visible("#member-value-satellites")
    set_checked(page, "#member-value-enabled")
    assert run_analysis(page) == ""
    page.click("#analysis-data")
    wait_for_dialog(page, "#results-dialog")
    rows = [
        row.split("\t")
        for row in page.locator(".summary-member-value tr").all_inner_texts()
    ]
    shares = {
        "coverage": "Region observed",
        "coincidence": "Region with coincidences",
        "latency": "Region downlinked",
    }
    assert rows[0][:3] == ["Without", "Kind", shares[analysis]]
    assert rows[1][0] == "Whole design"
    assert rows[1][2].endswith("%")
    without = {row[0]: row[1:] for row in rows[2:]}
    satellites = page.evaluate("() => tatc.design.satellites.map(s => s.system.name)")
    stations = ["GS"] if analysis == "latency" else []
    assert set(without) == {*satellites, *stations}
    for name in satellites:
        # each of two satellites of one orbit stands in for the other, unless
        # they must coincide
        assert without[name][0] == "Satellite"
        assert (without[name][1] == "0") == (analysis != "coincidence")
    if stations:
        # nothing is downlinked without the only station, the largest loss
        assert rows[2][0] == "GS"
        assert without["GS"][0] == "Ground station"
        assert without["GS"][1] == "\u2212" + rows[1][2].replace("%", " pts")
        assert without["GS"][2] == "none left"
    with page.expect_download() as download:
        page.click("text=Member value CSV")
    lines = download.value.path().read_text("utf-8").splitlines()
    assert lines[0].startswith("without,kind,satellites,")
    assert len(lines) == len(rows)


def test_data_volumes(page):
    add_sites_and_satellite(page)
    open_analysis_tab(page, "latency")
    set_checked(page, "#data-flow-enabled")
    set_value(page, "#data-flow-step", 0)
    assert "time step" in analysis_error(page)
    set_value(page, "#data-flow-step", 60)
    # the satellites have no data rate
    page.click("#analysis-run")
    page.wait_for_selector("#analysis-error")
    assert "data rate and a downlink rate" in page.inner_text("#analysis-error")
    page.evaluate("""() => _.forEach(tatc.design.satellites, item => {
        item.system.communications = {
            generation: {rate: 20e6},
            transmitters: [
                {type: "radio", link: "downlink", band: "X", max_data_rate: 100e6}
            ]
        };
        item.system.resources = {storage: 40e9};
    })""")
    page.evaluate("""() => _.forEach(tatc.design.stations, station => {
        station.communications = {antennas: 1};
    })""")
    set_checked(page, "#member-value-enabled")
    assert run_analysis(page) == ""
    summary = show_results(page)["summary"]
    for text in (
        "Data volumes",
        "Data stored onboard",
        "Data delivered",
        "Antenna time used",
        # 20 Mbit/s for 6 h, of 2 satellites with 5 GB of storage each
        "54 GB",
        "5 GB",
    ):
        assert text in summary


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
