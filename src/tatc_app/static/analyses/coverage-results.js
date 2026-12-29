// Results of coverage-like analyses (coverage, coincidence, and soundings, see
// `COVERAGE_TERMS`), which have the same statistics: how to show them by type.

import { coverageChart, histogramChart } from "../charts.js";
import { durationUnit, formatDuration, formatKilometers, formatShare, formatValue, showResultsTable } from "../index.js";
import { distributionDetail, renderMemberValue, renderResponseSummary, statTile, weightingNote } from "../summary.js";
import { COVERAGE_TERMS, RESPONSE_TERMS } from "../terms.js";
import { finiteValues, fixed2, hours, memberValueExtras, percent, pointColumns, pointRows, rangeFromZero, rangeOfValues, RESPONSE_DISPLAY_MODES, RESPONSE_METRICS, responseColumns, responseNote, responseValues } from "./results.js";

// --- Summary ---

// Formats a relative error (a share of the field's standard deviation).
function formatRelativeError(value) {
  return formatValue(100 * value) + "% of σ";
}

// Renders the summary of ground sample sizes (`sample_size` of a coverage
// summary) in a container.
function renderSampleSizeSummary(container, sizes) {
  container.append($("<div>").addClass("summary-section-title").text("Ground sample size"));
  container.append($("<div>").addClass("summary-section-note").text(
    "The size on the ground of each observation's sample: the larger of its pixel and pixel spacing, along and across track. " +
    "Only instruments with pixels (pointed, or conical with a beam width and sample spacing) have sizes."
  ));
  const tiles = $("<div>").addClass("summary-tiles").appendTo(container);
  if (sizes.median) {
    tiles.append(statTile("Median sample size", formatKilometers(sizes.median.median),
      "of points' median · 90th percentile " + formatKilometers(sizes.median.p90)));
  } else {
    tiles.append(statTile("Median sample size", "–", "no observation is sized"));
  }
  if (sizes.best) {
    tiles.append(statTile("Smallest sample size", formatKilometers(sizes.best.median),
      "median of points' smallest"));
  }
  tiles.append(statTile("Observations sized",
    formatShare(sizes.observations > 0 ? sizes.sized / sizes.observations : 0),
    sizes.sized.toLocaleString() + " of " + sizes.observations.toLocaleString()));
  if (sizes.max_sample_size) {
    tiles.append(statTile("At most " + formatKilometers(sizes.max_sample_size),
      formatShare(sizes.observations > 0 ? sizes.meeting / sizes.observations : 0),
      "of observations, which count toward coverage"));
  }
  if (sizes.median_histogram) {
    $("<div>").addClass("summary-charts").appendTo(container).append(
      histogramChart(sizes.median_histogram, "Median ground sample size",
        "Points with a sized observation", "Median sample size",
        { unit: { label: "km", seconds: 1000 } })
    );
  }
}

// Renders the summary of sampling sufficiency (`sufficiency` of a coverage
// summary) in a container.
function renderSufficiencySummary(container, sufficiency) {
  container.append($("<div>").addClass("summary-section-title").text("Sampling sufficiency"));
  container.append($("<div>").addClass("summary-section-note").text(
    "Error of estimating each point's mean of a field over the period from its samples, for a field " +
    "with a decorrelation time of " + formatDuration(sufficiency.decorrelation_time) +
    (sufficiency.standard_deviation ? " and a standard deviation (σ) of " + formatValue(sufficiency.standard_deviation) : "") +
    ". The estimate assumes a steady field without a daily cycle."
  ));
  const tiles = $("<div>").addClass("summary-tiles").appendTo(container);
  if (sufficiency.sufficient !== null && sufficiency.sufficient !== undefined) {
    tiles.append(statTile("Region meeting target", formatShare(sufficiency.sufficient),
      "sampling error at most " + formatRelativeError(sufficiency.target_relative_error)));
  }
  const error = sufficiency.relative_error;
  if (error) {
    tiles.append(statTile("Median sampling error", formatRelativeError(error.median),
      "90th percentile " + formatRelativeError(error.p90) +
      (sufficiency.sampling_error ? " · median " + formatValue(sufficiency.sampling_error.median) + " in field units" : "")));
  } else {
    tiles.append(statTile("Median sampling error", "–", "no point is observed"));
  }
  if (sufficiency.effective_samples) {
    tiles.append(statTile("Effective samples", formatValue(sufficiency.effective_samples.median),
      "median independent samples per point"));
  }
  if (sufficiency.max_gap) {
    const unit = durationUnit(sufficiency.max_gap.p90);
    tiles.append(statTile("Longest gap", formatDuration(sufficiency.max_gap.median, unit),
      "median · 90th percentile " + formatDuration(sufficiency.max_gap.p90, unit)));
  }
  tiles.append(statTile("Local time-of-day coverage", formatShare(sufficiency.local_time_coverage),
    "mean share of " + sufficiency.local_time_shares.length + " intervals of the day sampled"));

  const charts = $("<div>").addClass("summary-charts").appendTo(container);
  if (sufficiency.relative_error_histogram) {
    charts.append(histogramChart(sufficiency.relative_error_histogram, "Sampling error",
      "Observed points, relative to the field's standard deviation", "Sampling error",
      { unit: { label: "% of σ", seconds: 0.01 } }));
  }
  if (sufficiency.max_gap_histogram) {
    charts.append(histogramChart(sufficiency.max_gap_histogram, "Longest gap without a sample",
      "Including from the start and to the end of the period", "Longest gap"));
  }
  const bins = sufficiency.local_time_shares.length;
  if (bins > 0 && _.sum(sufficiency.local_time_shares) > 0) {
    charts.append(histogramChart({
      edges: _.map(_.range(bins + 1), function(i) { return 24 * i / bins; }),
      shares: sufficiency.local_time_shares
    }, "Samples by local time of day", "Local (mean solar) time of all samples", "Local time",
    { unit: { label: "h", seconds: 1 }, of: "samples" }));
  }
}

// Renders the summary of coverage (or coincidence or soundings, by `terms`, see
// `COVERAGE_TERMS`) results in a container.
export function renderCoverageSummary(container, summary, terms) {
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  tiles.append(statTile(terms.observed, formatShare(summary.observed),
    formatShare(summary.revisited) + " " + terms.twice));
  if (summary.revisit) {
    const unit = durationUnit(summary.revisit.p90);
    tiles.append(statTile(terms.revisit, formatDuration(summary.revisit.mean, unit),
      distributionDetail(summary.revisit, unit)));
  } else {
    tiles.append(statTile(terms.revisit, "–", terms.neverTwice));
  }
  if (summary.access) {
    tiles.append(statTile(terms.access, formatDuration(summary.access.mean),
      terms.accessDetail));
  }
  const charts = $("<div>").addClass("summary-charts").appendTo(root);
  charts.append(coverageChart(summary.coverage, terms));
  if (summary.revisit_histogram) {
    charts.append(histogramChart(summary.revisit_histogram, terms.revisit,
      terms.revisitPoints, terms.revisitAxis));
  }
  if (summary.sufficiency) {
    renderSufficiencySummary(root, summary.sufficiency);
  }
  if (summary.sample_size) {
    renderSampleSizeSummary(root, summary.sample_size);
  }
  const type = _.findKey(COVERAGE_TERMS, function(t) { return t === terms; });
  if (summary.event_response) {
    renderResponseSummary(root, summary.event_response, RESPONSE_TERMS[type]);
  }
  if (summary.member_value) {
    renderMemberValue(root, summary.member_value, coverageValueMetrics(summary.member_value, terms));
  }
  root.append($("<p>").addClass("small text-muted mb-0").text(weightingNote(summary)));
}

// The metrics of the value of members (see `renderMemberValue`).
function coverageValueMetrics(value, terms) {
  const given = function(key) { return _.isNumber(value.design[key]); };
  return _.filter([
    { key: "within_deadline", label: "Events answered by the deadline", kind: "share", shown: given("within_deadline") },
    { key: "observed", label: terms.observed, kind: "share", shown: true },
    { key: "revisited", label: terms.revisited, kind: "share", shown: true },
    { key: "responded", label: "Events answered", kind: "share", shown: given("responded") },
    { key: "response", label: "Mean response time", kind: "duration", shown: given("responded") },
    { key: "revisit", label: terms.revisit, kind: "duration", shown: true }
  ], "shown");
}

// --- Data ---

// Shows the statistics of points of coverage-like results, with those of their
// sampling sufficiency, ground sample sizes, and event response, if assessed.
// `options` are what differs by type: the `title`, the `note` on what the statistics
// are of, and any `accessTitle`, `columns` (and their `values` of a point's
// properties), `renderSummary`, and `extras` (more CSV files).
export function showCoverageData(analysis, onCompare, options) {
  const result = analysis.result;
  const terms = COVERAGE_TERMS[analysis.type];
  const sufficiency = result.summary && result.summary.sufficiency;
  const sampleSize = result.summary && result.summary.sample_size;
  const eventResponse = result.summary && result.summary.event_response;
  const km = function(meters) { return meters === null || meters === undefined ? null : meters / 1000; };
  let columns = pointColumns(analysis.type).concat(options.columns || [], [
    { title: options.accessTitle || terms.access + " (s)", key: "access_s", format: fixed2 },
    { title: terms.revisitAxis + " (h)", key: "revisit_h", format: fixed2 }
  ]);
  if (sufficiency) {
    columns = columns.concat(
      [{ title: "Sampling error (% of σ)", key: "relative_error_pct", format: fixed2 }],
      sufficiency.standard_deviation ? [{ title: "Sampling error", key: "sampling_error", format: fixed2 }] : [],
      [
        { title: "Effective samples", key: "effective_samples", format: fixed2 },
        { title: "Median time between samples (h)", key: "revisit_p50_h", format: fixed2 },
        { title: "90th pct. time between samples (h)", key: "revisit_p90_h", format: fixed2 },
        { title: "Longest gap (h)", key: "max_gap_h", format: fixed2 },
        { title: "Local-time coverage (%)", key: "local_time_pct", format: fixed2 }
      ]
    );
  }
  if (sampleSize) {
    columns = columns.concat(
      [
        { title: "Median sample size (km)", key: "sample_size_median_km", format: fixed2 },
        { title: "Smallest sample size (km)", key: "sample_size_min_km", format: fixed2 },
        { title: "Observations sized", key: "observations_sized" }
      ],
      sampleSize.max_sample_size
        ? [{ title: "Observations at most " + formatValue(sampleSize.max_sample_size / 1000) + " km", key: "observations_meeting" }]
        : []
    );
  }
  columns = columns.concat(responseColumns(eventResponse));
  showResultsTable({
    title: options.title,
    columns: columns,
    rows: pointRows(result, function(p) {
      return _.assign({ access_s: p.access, revisit_h: hours(p.revisit) }, options.values ? options.values(p) : {}, sufficiency ? {
        relative_error_pct: percent(p.relative_error),
        sampling_error: p.sampling_error,
        effective_samples: p.effective_samples,
        revisit_p50_h: hours(p.revisit_p50),
        revisit_p90_h: hours(p.revisit_p90),
        max_gap_h: hours(p.max_gap),
        local_time_pct: percent(p.local_time_coverage)
      } : {}, sampleSize ? {
        sample_size_median_km: km(p.sample_size_median),
        sample_size_min_km: km(p.sample_size_min),
        observations_sized: p.observations_sized,
        observations_meeting: p.observations_meeting
      } : {}, responseValues(eventResponse, p));
    }),
    filename: analysis.type + "-points",
    note: options.note +
      (sufficiency ? " " + terms.revisitAxis + " runs from the end of one to the start of the next; times between samples run between their midpoints." : "") +
      responseNote(eventResponse, analysis.type),
    summary: result.summary ? function(container) {
      (options.renderSummary || renderCoverageSummary)(container, result.summary, terms);
    } : null,
    onCompare: onCompare,
    extras: (options.extras || []).concat(memberValueExtras(result.summary, analysis.type, function(value) {
      return coverageValueMetrics(value, terms);
    }))
  });
}

// --- Display modes and comparison of runs ---

// The display modes of coverage-like results (see `COVERAGE_TERMS`), with
// the names of their events (such as "observations"): of their counts, the
// time since and between them, their sampling sufficiency, their ground
// sample sizes, and their event response (only of results that assess them).
export function coverageDisplayModes(terms, event) {
  return [
    {
      value: "samples", label: terms.samples + " so far (animated)", unit: "",
      range: rangeFromZero("samples"),
      pointValue: function(i, t, layer) { return layer.countStarted(i, t); }
    },
    {
      value: "since", label: "Time since last " + event + " (animated)", unit: "h",
      reverse: true,
      range: function(features, analysis) {
        const revisits = finiteValues(features, "revisit", 1 / 3600);
        return [0, revisits.length ? Math.max(1, _.max(revisits)) : analysis.duration / 3600];
      },
      pointValue: function(i, t, layer) { return layer.timeSince(i, t) / 3600; }
    },
    {
      value: "revisit", label: terms.revisit + " (final)", unit: "h",
      reverse: true, property: "revisit", scale: 1 / 3600,
      range: rangeOfValues("revisit", 1 / 3600)
    },
    {
      value: "final-samples", label: "Number of " + terms.samples.toLowerCase() + " (final)", unit: "",
      property: "samples",
      range: rangeFromZero("samples")
    },
    {
      value: "relative-error", label: "Sampling error, % of σ (final)", unit: "%",
      sufficiency: true, reverse: true, property: "relative_error", scale: 100,
      range: rangeOfValues("relative_error", 100)
    },
    {
      value: "effective-samples", label: "Effective independent samples (final)", unit: "",
      sufficiency: true, property: "effective_samples",
      range: rangeFromZero("effective_samples")
    },
    {
      value: "max-gap", label: "Longest gap without a sample (final)", unit: "h",
      sufficiency: true, reverse: true, property: "max_gap", scale: 1 / 3600,
      range: rangeOfValues("max_gap", 1 / 3600)
    },
    {
      value: "local-time", label: "Local time-of-day coverage (final)", unit: "%",
      sufficiency: true, property: "local_time_coverage", scale: 100,
      range: function() { return [0, 100]; }
    },
    {
      value: "sample-size", label: "Median ground sample size (final)", unit: "km",
      sampleSize: true, reverse: true, property: "sample_size_median", scale: 1 / 1000,
      range: rangeOfValues("sample_size_median", 1 / 1000)
    },
    {
      value: "best-sample-size", label: "Smallest ground sample size (final)", unit: "km",
      sampleSize: true, reverse: true, property: "sample_size_min", scale: 1 / 1000,
      range: rangeOfValues("sample_size_min", 1 / 1000)
    }
  ].concat(RESPONSE_DISPLAY_MODES);
}

// The metrics of runs of coverage-like analyses (see `COVERAGE_TERMS`).
export function coverageRunMetrics(terms) {
  const twice = terms.twice.charAt(0).toUpperCase() + terms.twice.slice(1);
  const revisit = terms.revisit.replace(/^Mean /, "");
  return {
    rows: [
      { label: terms.observed, value: function(s) { return s.observed; }, kind: "share" },
      { label: twice, value: function(s) { return s.revisited; }, kind: "share" },
      { label: terms.revisit, value: function(s) { return s.revisit && s.revisit.mean; }, kind: "duration" },
      { label: "Median " + revisit, value: function(s) { return s.revisit && s.revisit.median; }, kind: "duration" },
      { label: "90th percentile " + revisit, value: function(s) { return s.revisit && s.revisit.p90; }, kind: "duration" },
      { label: terms.access, value: function(s) { return s.access && s.access.mean; }, kind: "duration" },
      // sampling sufficiency (of runs that assess it)
      { label: "Meets target sampling error", optional: true, value: function(s) { return s.sufficiency && s.sufficiency.sufficient; }, kind: "share" },
      { label: "Median sampling error (% of σ)", optional: true, value: function(s) { return s.sufficiency && s.sufficiency.relative_error && s.sufficiency.relative_error.median; }, kind: "share" },
      { label: "Median effective samples", optional: true, value: function(s) { return s.sufficiency && s.sufficiency.effective_samples && s.sufficiency.effective_samples.median; }, kind: "number" },
      { label: "90th percentile longest gap", optional: true, value: function(s) { return s.sufficiency && s.sufficiency.max_gap && s.sufficiency.max_gap.p90; }, kind: "duration" },
      { label: "Local time-of-day coverage", optional: true, value: function(s) { return s.sufficiency && s.sufficiency.local_time_coverage; }, kind: "share" },
      // ground sample sizes (of runs that size them)
      { label: "Median ground sample size", optional: true, value: function(s) { return s.sample_size && s.sample_size.median && s.sample_size.median.median; }, kind: "length" },
      { label: "Max. sample size required", optional: true, value: function(s) { return s.sample_size && s.sample_size.max_sample_size; }, kind: "length" },
      ...RESPONSE_METRICS,
      { label: "Analysis period", value: function(s) { return _.last(s.coverage.times); }, kind: "duration" },
      { label: "Points", value: function(s) { return s.points; }, kind: "count" }
    ]
  };
}
