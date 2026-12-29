// Ground track swaths, and their coverage of a region.

import { refreshAnalysisInputs } from "../analysis-state.js";
import { coverageChart } from "../charts.js";
import { durationUnit, formatDuration, formatShare, formatValue, showResultsTable } from "../index.js";
import { boxPolygon, getRegionMask } from "../region.js";
import { distributionDetail, statTile } from "../summary.js";
import { COVERAGE_TERMS } from "../terms.js";
import { viewer } from "../viewer.js";
import { InputError, inputNumber } from "./options.js";
import { fixed2 } from "./results.js";

// Tests whether swaths are limited to the region.
function usesRegion() {
  return $("#swaths-region-enabled").is(":checked");
}

// Renders the summary of the swath coverage of a region in a container.
function renderRegionSummary(container, summary) {
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  tiles.append(statTile("Area observed", formatShare(summary.covered),
    "of " + formatValue(summary.area) + " km²"));
  if (summary.revisit) {
    const unit = durationUnit(summary.revisit.p90);
    tiles.append(statTile("Mean revisit time", formatDuration(summary.revisit.mean, unit),
      distributionDetail(summary.revisit, unit)));
  } else {
    tiles.append(statTile("Mean revisit time", "–",
      summary.observations ? "observed once" : "the region is not observed"));
  }
  tiles.append(statTile("Observations", summary.observations.toLocaleString(),
    summary.access ? "mean duration " + formatDuration(summary.access.mean) : "of any part of the region"));
  tiles.append(statTile("Longest gap", formatDuration(summary.max_gap),
    "without an observation, including the ends of the period"));
  const charts = $("<div>").addClass("summary-charts").appendTo(root);
  charts.append(coverageChart(summary.coverage, COVERAGE_TERMS.region));
  const coincidence = summary.coincidence;
  if (coincidence) {
    root.append($("<div>").addClass("summary-section-title").text("Coincident swaths"));
    const common = $("<div>").addClass("summary-tiles").appendTo(root);
    common.append(statTile("Area in common", formatShare(coincidence.common),
      "observed by two satellites within the time difference"));
    common.append(statTile("Coincident footprints", coincidence.pairs.toLocaleString(),
      coincidence.time_difference
        ? "median " + formatDuration(coincidence.time_difference.median) + " apart"
        : "pairs of overlapping footprints"));
    $("<div>").addClass("summary-charts").appendTo(root).append(
      coverageChart(coincidence.coverage, COVERAGE_TERMS.regionCommon));
  }
  root.append($("<p>").addClass("small text-muted mb-0").text(
    "Areas are of the swaths' footprints sampled every step, measured on the WGS 84 ellipsoid."));
}

export const SWATHS = {
  label: "Ground Track Swaths",
  description: "Ground track swaths of the checked instruments, accumulating in segments over the animation. " +
    "Limited to a region, also the share of its area observed over the analysis period, its observations and revisit, " +
    "and optionally the areas several satellites observe in common within a time difference.",
  region: usesRegion,
  grid: false,
  endpoint: "/analyze/swaths",
  readInputs: function(base) {
    const step = Number($("#swaths-step").val());
    const segment = Number($("#swaths-segment").val());
    if (!(step > 0) || !(segment > 0)) {
      throw new InputError("The step and segment must be positive.");
    }
    const region = usesRegion();
    let coincidence = null;
    if (region && $("#swaths-coincidence-enabled").is(":checked")) {
      const minutes = Number($("#swaths-coincidence-difference").val());
      if (!(minutes >= 0)) {
        throw new InputError("The maximum time difference must not be negative.");
      }
      coincidence = {
        max_time_difference: minutes * 60,
        platforms: $("#swaths-coincidence-platforms").val()
      };
    }
    // swaths over the animation; with a region, its coverage over the
    // analysis period (a global region is the whole globe, not none)
    return _.assign(base, {
      region: region ? (getRegionMask() || boxPolygon(-180, -90, 180, 90)) : null,
      instrument_index: null,
      step: step,
      segment: segment * 60,
      coincidence: coincidence
    });
  },
  writeInputs: function(request) {
    $("#swaths-step").val(request.step);
    if (request.segment) {
      $("#swaths-segment").val(request.segment / 60);
    }
    $("#swaths-region-enabled").prop("checked", Boolean(request.region)).trigger("change");
    const coincidence = request.coincidence;
    $("#swaths-coincidence-enabled").prop("checked", Boolean(coincidence));
    $("#swaths-coincidence-options").toggle(Boolean(coincidence));
    if (coincidence) {
      $("#swaths-coincidence-difference").val(inputNumber((coincidence.max_time_difference || 0) / 60));
      $("#swaths-coincidence-platforms").val(coincidence.platforms || "members");
    }
  },
  showData: function(analysis, onCompare) {
    const result = analysis.result;
    if (!result.summary) {
      showResultsTable({
        title: "Swath Segments",
        columns: [
          { title: "Satellite", key: "satellite" },
          { title: "Instrument", key: "instrument" },
          { title: "Start (UTC)", key: "start" },
          { title: "End (UTC)", key: "end" }
        ],
        rows: _.map(result.swaths.features, "properties"),
        filename: "swath-segments",
        note: "Segments over the animation; each appears once it ends. Download the full geometry with the API."
      });
      return;
    }
    // over a region: its observations, with the swath segments as extras
    const segments = {
      label: "Swath segments CSV",
      filename: "swath-segments.csv",
      columns: ["satellite", "instrument", "start", "end"],
      rows: _.map(result.swaths.features, function(feature) {
        const p = feature.properties;
        return [p.satellite, p.instrument, p.start, p.end];
      })
    };
    const epoch = new Date(analysis.payload.start).getTime();
    const iso = function(seconds) { return new Date(epoch + seconds * 1000).toISOString(); };
    showResultsTable({
      title: "Observations of the Region",
      columns: [
        { title: "Satellites", key: "satellite" },
        { title: "Instruments", key: "instrument" },
        { title: "Start (UTC)", key: "start_utc" },
        { title: "End (UTC)", key: "end_utc" },
        { title: "Duration (min)", key: "duration_min", format: fixed2 }
      ],
      rows: _.map(result.observations, function(o) {
        return {
          satellite: o.satellite,
          instrument: o.instrument,
          start_utc: iso(o.start),
          end_utc: iso(o.end),
          duration_min: (o.end - o.start) / 60
        };
      }),
      filename: "region-observations",
      note: "Periods over the analysis period when any part of the region is observed (overlapping observations merged). " +
        "Swaths show over the animation: click a row within it to jump to it.",
      summary: function(container) { renderRegionSummary(container, result.summary); },
      onCompare: onCompare,
      extras: [segments],
      onRowClick: function(row) {
        const start = Cesium.JulianDate.fromIso8601(row.start_utc);
        if (Cesium.JulianDate.greaterThan(start, viewer.clock.stopTime)) {
          return;
        }
        viewer.clock.currentTime = start;
        viewer.clock.shouldAnimate = true;
        $("#results-dialog").modal("hide");
      }
    });
  },
  // (over a region)
  runMetrics: {
    curveTerms: COVERAGE_TERMS.region,
    rows: [
      { label: "Area observed", value: function(s) { return s.covered; }, kind: "share" },
      { label: "Observations of the region", value: function(s) { return s.observations; }, kind: "count" },
      { label: "Mean revisit time", value: function(s) { return s.revisit && s.revisit.mean; }, kind: "duration" },
      { label: "90th percentile revisit time", value: function(s) { return s.revisit && s.revisit.p90; }, kind: "duration" },
      { label: "Longest gap", value: function(s) { return s.max_gap; }, kind: "duration" },
      { label: "Area in common", optional: true, value: function(s) { return s.coincidence && s.coincidence.common; }, kind: "share" },
      { label: "Coincident footprints", optional: true, value: function(s) { return s.coincidence && s.coincidence.pairs; }, kind: "count" },
      { label: "Region area (km²)", value: function(s) { return s.area; }, kind: "number" },
      { label: "Analysis period", value: function(s) { return _.last(s.coverage.times); }, kind: "duration" }
    ]
  },
  updatePanels: function() {
    $("#swaths-region-options").toggle(usesRegion());
  },
  setup: function() {
    $("#swaths-region-enabled").change(refreshAnalysisInputs);
    $("#swaths-coincidence-enabled").change(function() {
      $("#swaths-coincidence-options").toggle($(this).is(":checked"));
    });
  }
};
