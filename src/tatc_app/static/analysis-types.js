// The types of analyses of the Analysis tab (`ANALYSES`, in the order of its
// select): each reads its request from the inputs of the tab
// (`readInputs`), sets those inputs from a request, as of a saved run
// (`writeInputs`), and shows the data of its results (`showData`).

import { usesRegion } from "./analysis.js";
import { design } from "./design-state.js";
import { formatDuration, formatValue, showResultsTable } from "./index.js";
import { matchesRegion, readMatchups, showMatchupData, writeMatchups } from "./matchups.js";
import { boxPolygon, getCellsSpec, getPointsSpec, getRegionMask } from "./region.js";
import { readSweep, showSweepData, writeSweep } from "./sweep.js";
import { showTaskingData, readTasking, tasksGrid, writeTasking } from "./tasking.js";
import { memberValueMetrics, renderCoverageSummary, renderLatencySummary, renderRegionSummary, renderSoundingSummary } from "./summary.js";
import { COVERAGE_TERMS, RESPONSE_TERMS } from "./terms.js";
import { viewer } from "./viewer.js";

// An invalid input of an analysis, shown as the error of the Analysis tab.
export class InputError extends Error {}

// --- Inputs shared by analyses ---

// Gets a number input, or null if blank.
export function optionalNumber(selector) {
  const text = String($(selector).val()).trim();
  return text === "" ? null : Number(text);
}

// Rounds a number to show in an input.
export function inputNumber(value) {
  return Number(Number(value).toFixed(6));
}

// The points and cells of the region (see region.js).
function readGrid() {
  return { points: getPointsSpec(), cells: getCellsSpec() };
}

// Reads the options of sampling sufficiency, or null if not assessed.
function readSufficiency() {
  if (!$("#sufficiency-enabled").is(":checked")) {
    return null;
  }
  const decorrelation = Number($("#sufficiency-decorrelation").val()) *
    Number($("#sufficiency-decorrelation-unit").val());
  const sigma = optionalNumber("#sufficiency-sigma");
  const target = optionalNumber("#sufficiency-target");
  const bins = Number($("#sufficiency-bins").val());
  if (!(decorrelation > 0)) {
    throw new InputError("The decorrelation time must be positive.");
  }
  if (sigma !== null && !(sigma > 0)) {
    throw new InputError("The field's standard deviation must be positive (or blank).");
  }
  if (target !== null && !(target > 0)) {
    throw new InputError("The target error must be positive (or blank).");
  }
  if (!(Number.isInteger(bins) && bins >= 1 && bins <= 24)) {
    throw new InputError("The number of local-time bins must be a whole number from 1 to 24.");
  }
  return {
    decorrelation_time: decorrelation,
    standard_deviation: sigma,
    target_relative_error: target === null ? null : target / 100,
    local_time_bins: bins
  };
}

// Sets the inputs of sampling sufficiency from its options (none to turn it
// off).
function writeSufficiency(sufficiency) {
  $("#sufficiency-enabled").prop("checked", Boolean(sufficiency));
  $("#sufficiency-options").toggle(Boolean(sufficiency));
  if (!sufficiency) {
    return;
  }
  const seconds = Number(sufficiency.decorrelation_time);
  if (seconds > 0) {
    const unit = seconds >= 86400 && seconds % 86400 == 0 ? 86400 : 3600;
    $("#sufficiency-decorrelation-unit").val(String(unit));
    $("#sufficiency-decorrelation").val(inputNumber(seconds / unit));
  }
  const sigma = sufficiency.standard_deviation;
  $("#sufficiency-sigma").val(sigma === null || sigma === undefined ? "" : sigma);
  const target = sufficiency.target_relative_error;
  $("#sufficiency-target").val(target === null || target === undefined ? "" : inputNumber(100 * target));
  if (sufficiency.local_time_bins) {
    $("#sufficiency-bins").val(sufficiency.local_time_bins);
  }
}

// Reads the options of ground sample sizes, or null if not sized.
function readSampleSize() {
  if (!$("#sample-size-enabled").is(":checked")) {
    return null;
  }
  const km = optionalNumber("#sample-size-max");
  if (km !== null && !(km > 0)) {
    throw new InputError("The maximum sample size must be positive (or blank).");
  }
  return { max_sample_size: km === null ? null : km * 1000 };
}

// Sets the inputs of ground sample sizes from their options (none to turn
// them off).
function writeSampleSize(sampleSize) {
  $("#sample-size-enabled").prop("checked", Boolean(sampleSize));
  $("#sample-size-options").toggle(Boolean(sampleSize));
  const max = sampleSize && sampleSize.max_sample_size;
  $("#sample-size-max").val(max ? inputNumber(max / 1000) : "");
}

// Reads the options of event response, or null if not assessed.
function readEventResponse() {
  if (!$("#event-response-enabled").is(":checked")) {
    return null;
  }
  const deadline = optionalNumber("#event-response-deadline");
  if (deadline !== null && !(deadline > 0)) {
    throw new InputError("The deadline must be positive (or blank).");
  }
  return {
    deadline: deadline === null ? null : deadline * Number($("#event-response-deadline-unit").val())
  };
}

// Reads a non-negative number input, scaled to SI units (blank for none, or
// for a default).
function readAmount(selector, name, scale, blank) {
  const value = optionalNumber(selector);
  if (value === null) {
    return blank;
  }
  if (!(value >= 0)) {
    throw new InputError("The " + name + " must not be negative.");
  }
  return value * scale;
}

// Reads the options of crosslinks, or null for none.
function readCrosslinks() {
  if (!$("#crosslinks-enabled").is(":checked")) {
    return null;
  }
  const range = readAmount("#crosslinks-range", "maximum range", 1000, null);
  if (range === 0) {
    throw new InputError("The maximum range must be positive (or blank).");
  }
  return {
    links: $("#crosslinks-links").val(),
    min_grazing_altitude: readAmount("#crosslinks-altitude", "minimum grazing altitude", 1000, 0),
    max_range: range,
    crosslink_time: readAmount("#crosslinks-time", "time of a crosslink", 1, 0),
    buffer_time: readAmount("#crosslinks-buffer", "time between crosslinks", 1, 0)
  };
}

// Sets the inputs of crosslinks from their options (none to turn them off).
function writeCrosslinks(crosslinks) {
  $("#crosslinks-enabled").prop("checked", Boolean(crosslinks));
  $("#crosslinks-options").toggle(Boolean(crosslinks));
  if (!crosslinks) {
    return;
  }
  $("#crosslinks-links").val(crosslinks.links || "all");
  $("#crosslinks-altitude").val(inputNumber((crosslinks.min_grazing_altitude || 0) / 1000));
  $("#crosslinks-range").val(crosslinks.max_range ? inputNumber(crosslinks.max_range / 1000) : "");
  $("#crosslinks-time").val(inputNumber(crosslinks.crosslink_time || 0));
  $("#crosslinks-buffer").val(inputNumber(crosslinks.buffer_time || 0));
}

// The rows of a CSV file of a timeline of links between satellites (its
// members) and targets.
function timelineRows(timeline) {
  const epoch = new Date(timeline.epoch).getTime();
  return _.map(timeline.start, function(start, k) {
    const end = timeline.end[k];
    return [
      timeline.members[timeline.member[k]],
      timeline.targets[timeline.target[k]],
      new Date(epoch + start * 1000).toISOString(),
      end === null ? "" : new Date(epoch + end * 1000).toISOString(),
      end === null ? "" : (end - start).toFixed(1)
    ];
  });
}

// The CSV file of a timeline of links, or none without it.
export function timelineExtras(timeline, label, filename, target) {
  return timeline ? [{
    label: label,
    filename: filename,
    columns: ["satellite", target, "start", "end", "duration_s"],
    rows: timelineRows(timeline)
  }] : [];
}

// Reads the options of data volumes, or null if not analyzed.
function readDataFlow() {
  if (!$("#data-flow-enabled").is(":checked")) {
    return null;
  }
  const step = Number($("#data-flow-step").val());
  if (!(step >= 1)) {
    throw new InputError("The time step of data volumes must be at least 1 second.");
  }
  if ($("#crosslinks-enabled").is(":checked")) {
    throw new InputError("Data volumes cannot be analyzed with crosslinks between satellites: turn one off.");
  }
  return { step: step };
}

// Sets the inputs of data volumes from their options (none to turn them off).
function writeDataFlow(dataFlow) {
  $("#data-flow-enabled").prop("checked", Boolean(dataFlow));
  $("#data-flow-options").toggle(Boolean(dataFlow));
  $("#data-flow-step").val(inputNumber((dataFlow && dataFlow.step) || 30));
}

// The CSV files of data volumes (none if not analyzed, by their summary).
function dataFlowExtras(flow) {
  return flow ? [{
    label: "Satellite data CSV",
    filename: "latency-satellite-data.csv",
    columns: ["satellite", "generated_bits", "delivered_bits", "lost_bits", "stored_bits", "peak_stored_bits", "storage_bits"],
    rows: _.map(flow.satellites, function(s) {
      return [s.name, s.generated, s.delivered, s.lost, s.stored, s.peak_stored, s.storage];
    })
  }, {
    label: "Receiver data CSV",
    filename: "latency-receiver-data.csv",
    columns: ["receiver", "relay", "antennas", "busy_share", "volume_bits"],
    rows: _.map(flow.receivers, function(r) { return [r.name, r.relay, r.antennas, r.busy, r.volume]; })
  }] : [];
}

// Sets the inputs of event response from its options (none to turn it off).
function writeEventResponse(eventResponse) {
  $("#event-response-enabled").prop("checked", Boolean(eventResponse));
  $("#event-response-options").toggle(Boolean(eventResponse));
  const seconds = Number(eventResponse && eventResponse.deadline);
  if (seconds > 0) {
    // the largest unit of which it is a whole number (or else minutes)
    const unit = _.find([86400, 3600], function(u) { return seconds % u == 0; }) || 60;
    $("#event-response-deadline-unit").val(String(unit));
    $("#event-response-deadline").val(inputNumber(seconds / unit));
  } else {
    $("#event-response-deadline").val("");
  }
}

// Reads the options of the value of each member, or null if not measured.
function readMemberValue() {
  return $("#member-value-enabled").is(":checked")
    ? { satellites: $("#member-value-satellites").val() }
    : null;
}

// Sets the inputs of the value of each member from its options (none to turn it
// off).
function writeMemberValue(memberValue) {
  $("#member-value-enabled").prop("checked", Boolean(memberValue));
  $("#member-value-options").toggle(Boolean(memberValue));
  $("#member-value-satellites").val((memberValue && memberValue.satellites) || "members");
}

// The CSV file of the value of each member of the design (none if not measured,
// by the summary of results of a type): the metrics of the design, and those
// without each member.
export function memberValueExtras(summary, type) {
  const value = summary && summary.member_value;
  if (!value) {
    return [];
  }
  const metrics = memberValueMetrics(value, type);
  const row = function(name, kind, satellites, values) {
    return [name, kind, satellites].concat(_.map(metrics, function(m) { return values[m.key]; }));
  };
  return [{
    label: "Member value CSV",
    filename: type + "-member-value.csv",
    columns: ["without", "kind", "satellites"].concat(_.map(metrics, function(m) {
      return m.key + { share: "", number: "", duration: "_s", volume: "_bits" }[m.kind];
    })),
    rows: [row("", "", null, value.design)].concat(_.map(value.members, function(m) {
      return row(m.name, m.kind, m.satellites, m.without);
    }))
  }];
}

// Reads the options of coincident observations.
function readCoincidence() {
  const minPlatforms = Number($("#coincidence-min").val());
  const minutes = Number($("#coincidence-difference").val());
  if (!(Number.isInteger(minPlatforms) && minPlatforms >= 2 && minPlatforms <= 20)) {
    throw new InputError("The number of platforms at once must be a whole number from 2 to 20.");
  }
  if (!(minutes >= 0)) {
    throw new InputError("The maximum time difference must not be negative.");
  }
  return {
    min_platforms: minPlatforms,
    max_time_difference: minutes * 60,
    instantaneous: $("#coincidence-instantaneous").is(":checked"),
    platforms: $("#coincidence-platforms").val()
  };
}

// Sets the inputs of coincident observations from a request.
function writeCoincidence(request) {
  $("#coincidence-min").val(request.min_platforms || 2);
  $("#coincidence-difference").val(inputNumber((request.max_time_difference || 0) / 60));
  $("#coincidence-instantaneous").prop("checked", Boolean(request.instantaneous));
  $("#coincidence-platforms").val(request.platforms || "members");
}

// --- Data shared by analyses ---

function fixed2(value) {
  return Number(value).toFixed(2);
}

function hours(seconds) {
  return seconds === null ? null : seconds / 3600;
}

function percent(share) {
  return share === null || share === undefined ? null : 100 * share;
}

// The columns of the event response of points (none if not assessed, by its
// summary).
function responseColumns(summary) {
  if (!summary) {
    return [];
  }
  return [
    { title: "Events answered (%)", key: "responded_pct", format: fixed2 },
    { title: "Mean response (h)", key: "response_h", format: fixed2 },
    { title: "Median response (h)", key: "response_p50_h", format: fixed2 },
    { title: "90th pct. response (h)", key: "response_p90_h", format: fixed2 },
    { title: "Longest response (h)", key: "max_response_h", format: fixed2 }
  ].concat(summary.deadline
    ? [{ title: "Answered within " + formatDuration(summary.deadline) + " (%)", key: "within_deadline_pct", format: fixed2 }]
    : []);
}

// The values of the event response of a point (see `responseColumns`).
function responseValues(summary, p) {
  return summary ? {
    responded_pct: percent(p.responded),
    response_h: hours(p.response),
    response_p50_h: hours(p.response_p50),
    response_p90_h: hours(p.response_p90),
    max_response_h: hours(p.max_response),
    within_deadline_pct: percent(p.within_deadline)
  } : {};
}

// The note on the event response of points of results of a type.
function responseNote(summary, type) {
  return summary
    ? " Response is the time from an event, equally likely to begin at any time of the period, to " + RESPONSE_TERMS[type].answer + "."
    : "";
}

// The columns of the statistics of points shared by results of a type.
function pointColumns(type) {
  return [
    { title: "Target", key: "target_hash" },
    { title: "Latitude (°)", key: "latitude_deg", format: fixed2 },
    { title: "Longitude (°)", key: "longitude_deg", format: fixed2 },
    { title: (COVERAGE_TERMS[type] || COVERAGE_TERMS.coverage).samples, key: "samples" }
  ];
}

// The rows of the statistics of points of results, with the shared columns
// (see `pointColumns`) and the values of each point's properties.
function pointRows(result, values) {
  return _.map(result.points.features, function(feature) {
    return _.assign({
      target_hash: feature.properties.target_hash,
      latitude_deg: feature.geometry.coordinates[1],
      longitude_deg: feature.geometry.coordinates[0],
      samples: feature.properties.samples
    }, values(feature.properties));
  });
}

// The CSV file of the soundings of a result.
function soundingExtras(soundings) {
  const epoch = new Date(soundings.epoch).getTime();
  return [{
    label: "Soundings CSV",
    filename: "soundings.csv",
    columns: ["satellite", "instrument", "kind", "time", "latitude_deg", "longitude_deg", "transmitter", "direction"],
    rows: _.map(soundings.time, function(time, i) {
      const source = soundings.sources[soundings.source[i]];
      return [
        source.satellite, source.instrument, source.kind, new Date(epoch + time * 1000).toISOString(),
        soundings.latitude[i], soundings.longitude[i], soundings.transmitters[soundings.transmitter[i]] || "",
        { 0: "setting", 1: "rising" }[soundings.rising[i]] || ""
      ];
    })
  }];
}

// Shows the statistics of points of coverage, coincidence, or sounding results,
// with those of their sampling sufficiency, ground sample sizes, and event
// response, if assessed.
function showCoverageData(analysis, onCompare) {
  const result = analysis.result;
  const terms = COVERAGE_TERMS[analysis.type];
  const coincidence = analysis.type == "coincidence";
  const soundings = analysis.type == "soundings";
  const sufficiency = result.summary && result.summary.sufficiency;
  const sampleSize = result.summary && result.summary.sample_size;
  const eventResponse = result.summary && result.summary.event_response;
  const km = function(meters) { return meters === null || meters === undefined ? null : meters / 1000; };
  let columns = pointColumns(analysis.type).concat(soundings ? [{ title: "Soundings", key: "soundings" }] : [], [
    { title: coincidence || soundings ? terms.access + " (s)" : "Mean access (s)", key: "access_s", format: fixed2 },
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
    title: { coverage: "Coverage", coincidence: "Coincidence", soundings: "Sounding" }[analysis.type] + " Statistics",
    columns: columns,
    rows: pointRows(result, function(p) {
      return _.assign({ access_s: p.access, revisit_h: hours(p.revisit), soundings: p.soundings }, sufficiency ? {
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
    note: (coincidence
      ? "Statistics of the coincident observations of each point over the analysis period: periods when enough platforms observe it at once."
      : soundings
      ? "Statistics of the soundings within the radius of each point over the analysis period. Those that overlap in time count once in times sounded."
      : "Statistics of each point over the analysis period. Overlapping observations by several satellites count once.") +
      (sufficiency ? " " + terms.revisitAxis + " runs from the end of one to the start of the next; times between samples run between their midpoints." : "") +
      responseNote(eventResponse, analysis.type),
    summary: result.summary ? function(container) {
      if (soundings) {
        renderSoundingSummary(container, result.summary);
      } else {
        renderCoverageSummary(container, result.summary, terms);
      }
    } : null,
    onCompare: onCompare,
    extras: (soundings ? soundingExtras(result.soundings) : []).concat(memberValueExtras(result.summary, analysis.type))
  });
}

// --- Analysis types ---

// For each analysis: whether it analyzes a region (or a function that tests it,
// if it may, see `usesRegion`), whether it samples a grid of points and cells of the
// region (or else analyzes the region itself, shown by its outline), and
// whether it shows its results with a layer of targets (points and cells
// colored by a metric, see `DISPLAY_MODES`). `readInputs(base)` adds its
// inputs to the inputs shared by all analyses (see `getBasePayload`),
// throwing an `InputError` if invalid. It takes the sounders of satellites if
// `sounders`, or else their other instruments. The viewer animates results, unless
// `animated` is false. `showData(analysis, onCompare)`
// shows its results (see `analysisResult`).
export const ANALYSES = {
  coverage: {
    label: "Coverage and Revisit",
    description: "Observations of a grid of points (and cells) by the checked instruments of the checked satellites. " +
      "Animates observations accumulating over the analysis period, or shows final revisit statistics.",
    region: true,
    grid: true,
    targetLayer: true,
    endpoint: "/analyze/coverage",
    readInputs: function(base) {
      return _.assign(base, readGrid(), {
        sufficiency: readSufficiency(),
        sample_size: readSampleSize(),
        event_response: readEventResponse(),
        member_value: readMemberValue()
      });
    },
    writeInputs: function(request) {
      writeSufficiency(request.sufficiency);
      writeSampleSize(request.sample_size);
      writeEventResponse(request.event_response);
      writeMemberValue(request.member_value);
    },
    showData: showCoverageData
  },
  coincidence: {
    label: "Coincident Observations",
    description: "Periods when several of the checked satellites (or satellites and constellations) observe a point of the grid at once, " +
      "as for cross-calibration or multi-sensor matchups. Animates coincidences accumulating, or shows final statistics.",
    region: true,
    grid: true,
    targetLayer: true,
    endpoint: "/analyze/coincidence",
    readInputs: function(base) {
      return _.assign(base, readGrid(), {
        sufficiency: readSufficiency(),
        sample_size: readSampleSize(),
        event_response: readEventResponse(),
        member_value: readMemberValue()
      }, readCoincidence());
    },
    writeInputs: function(request) {
      writeCoincidence(request);
      writeSufficiency(request.sufficiency);
      writeSampleSize(request.sample_size);
      writeEventResponse(request.event_response);
      writeMemberValue(request.member_value);
    },
    showData: showCoverageData
  },
  swaths: {
    label: "Ground Track Swaths",
    description: "Ground track swaths of the checked instruments, accumulating in segments over the animation. " +
      "Limited to a region, also the share of its area observed over the analysis period, its observations and revisit, " +
      "and optionally the areas several satellites observe in common within a time difference.",
    region: function() { return $("#swaths-region-enabled").is(":checked"); },
    grid: false,
    targetLayer: false,
    endpoint: "/analyze/swaths",
    readInputs: function(base) {
      const step = Number($("#swaths-step").val());
      const segment = Number($("#swaths-segment").val());
      if (!(step > 0) || !(segment > 0)) {
        throw new InputError("The step and segment must be positive.");
      }
      const region = usesRegion("swaths");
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
    }
  },
  soundings: {
    label: "Soundings",
    description: "Radio occultations, limb scans, and reflections of navigation signals by the checked sounders, " +
      "and how they cover a grid of points. Animates soundings accumulating, or shows final statistics.",
    region: true,
    grid: true,
    targetLayer: true,
    sounders: true,
    endpoint: "/analyze/soundings",
    readInputs: function(base) {
      const radius = Number($("#soundings-radius").val());
      const step = Number($("#soundings-step").val());
      if (!(radius > 0 && radius <= 2000)) {
        throw new InputError("The radius of a sounding must be positive, up to 2000 km.");
      }
      if (!(Number.isInteger(step) && step >= 1 && step <= 3600)) {
        throw new InputError("The step of reflections must be a whole number of seconds from 1 to 3600.");
      }
      return _.assign(base, readGrid(), {
        radius: radius * 1000,
        reflection_step: step,
        sufficiency: readSufficiency(),
        event_response: readEventResponse(),
        member_value: readMemberValue()
      });
    },
    writeInputs: function(request) {
      $("#soundings-radius").val(inputNumber((request.radius || 250e3) / 1000));
      $("#soundings-step").val(inputNumber(request.reflection_step || 60));
      writeSufficiency(request.sufficiency);
      writeEventResponse(request.event_response);
      writeMemberValue(request.member_value);
    },
    showData: showCoverageData
  },
  latency: {
    label: "Data Latency (Ground Stations)",
    description: "Latency from the observation of each point to its downlink at a ground station, directly or " +
      "through relays and crosslinks. Animates these links and observations awaiting downlink.",
    region: true,
    grid: true,
    targetLayer: true,
    endpoint: "/analyze/latency",
    readInputs: function(base) {
      if (design.stations.length == 0 && design.relays.length == 0) {
        throw new InputError("Add at least one ground station or relay.");
      }
      return _.assign(base, readGrid(), {
        stations: design.stations,
        relays: design.relays,
        crosslinks: readCrosslinks(),
        during_contact: $("#latency-contact").val(),
        onboard_processing: readAmount("#latency-onboard", "onboard processing time", 60, 0),
        processing: readAmount("#latency-processing", "ground processing time", 60, 0),
        data_flow: readDataFlow(),
        event_response: readEventResponse(),
        member_value: readMemberValue()
      });
    },
    writeInputs: function(request) {
      if (request.during_contact) {
        $("#latency-contact").val(request.during_contact);
      }
      writeCrosslinks(request.crosslinks);
      $("#latency-onboard").val(inputNumber((request.onboard_processing || 0) / 60));
      $("#latency-processing").val(inputNumber((request.processing || 0) / 60));
      writeDataFlow(request.data_flow);
      writeEventResponse(request.event_response);
      writeMemberValue(request.member_value);
    },
    showData: function(analysis, onCompare) {
      const result = analysis.result;
      const eventResponse = result.summary && result.summary.event_response;
      showResultsTable({
        title: "Data Latency Statistics",
        columns: pointColumns("latency").concat(
          [{ title: "Mean latency (h)", key: "latency_h", format: fixed2 }],
          responseColumns(eventResponse)
        ),
        rows: pointRows(result, function(p) {
          return _.assign({ latency_h: hours(p.latency) }, responseValues(eventResponse, p));
        }),
        filename: "latency-points",
        note: "Statistics of each point over the analysis period." + responseNote(eventResponse, "latency"),
        summary: result.summary ? function(container) { renderLatencySummary(container, result.summary); } : null,
        onCompare: onCompare,
        extras: (result.summary && result.summary.stations ? [{
          label: "Stations CSV",
          filename: "latency-stations.csv",
          columns: ["ground_station", "contacts", "duration_s", "mean_duration_s", "mean_gap_s", "longest_gap_s"],
          rows: _.map(result.summary.stations, function(s) {
            return [s.name, s.contacts, s.duration, s.mean_duration, s.mean_gap, s.longest_gap];
          })
        }] : []).concat(
          dataFlowExtras(result.summary && result.summary.data_flow),
          memberValueExtras(result.summary, "latency"),
          timelineExtras(result.contacts, "Contacts CSV", "latency-contacts.csv", "ground_station"),
          timelineExtras(result.relay_contacts, "Relay contacts CSV", "latency-relay-contacts.csv", "relay_satellite"),
          timelineExtras(result.links, "Links CSV", "latency-links.csv", "ground_station"),
          timelineExtras(result.relay_links, "Relay links CSV", "latency-relay-links.csv", "relay_satellite"),
          timelineExtras(result.crosslinks, "Crosslinks CSV", "latency-crosslinks.csv", "crosslink_satellite")
        )
      });
    }
  },
  sweep: {
    label: "Design Sweep",
    description: "Coverage, size, and cost of every combination of values of parameters of the design, such as altitudes " +
      "and numbers of satellites, to find those that trade off best.",
    region: true,
    grid: true,
    targetLayer: false,
    animated: false,
    endpoint: "/analyze/sweep",
    readInputs: function(base) {
      return readSweep(base, getPointsSpec(), readEventResponse());
    },
    writeInputs: function(request) {
      writeSweep(request);
      writeEventResponse(request.event_response);
    },
    showData: showSweepData
  },
  tasking: {
    label: "Tasking of Agile Satellites",
    description: "Schedule of images of requested targets by satellites that turn to point at one at a time, within the field of " +
      "regard of the first checked instrument of each. Shows the images each satellite takes, and the requests left out.",
    region: tasksGrid,
    grid: true,
    targetLayer: false,
    endpoint: "/analyze/tasking",
    readInputs: function(base) {
      return _.assign(readTasking(base), { member_value: readMemberValue() });
    },
    writeInputs: function(request) {
      writeTasking(request);
      writeMemberValue(request.member_value);
    },
    showData: showTaskingData
  },
  matchups: {
    label: "Surface, Radar, and Air Matchups",
    description: "When the checked satellites observe the same places as surface stations, weather radars, and aircraft, " +
      "to validate or complement their data. Animates matchups accumulating, or shows final statistics.",
    region: matchesRegion,
    grid: false,
    targetLayer: true,
    endpoint: "/analyze/matchups",
    readInputs: function(base) {
      return _.assign(readMatchups(base), { member_value: readMemberValue() });
    },
    writeInputs: function(request) {
      writeMatchups(request);
      writeMemberValue(request.member_value);
    },
    showData: showMatchupData
  },
  access: {
    label: "Point Access (Overflight)",
    description: "Accesses of selected target points by each satellite, with lines of sight " +
      "animated during each access and a table of access windows.",
    region: false,
    grid: false,
    targetLayer: false,
    endpoint: "/analyze/overflight",
    readInputs: function(base) {
      if (design.targets.length == 0) {
        throw new InputError("Add at least one target point.");
      }
      return _.assign(base, {
        points: _.map(design.targets, function(target, i) {
          return { id: i, latitude: target.latitude, longitude: target.longitude };
        }),
        omit_solar: !$("#access-solar").is(":checked")
      });
    },
    writeInputs: function(request) {
      $("#access-solar").prop("checked", !request.omit_solar);
    },
    showData: function(analysis) {
      const result = analysis.result;
      const ids = _.map(result.points.features, function(f) { return f.properties.id; });
      const hashes = _.map(result.points.features, function(f) { return f.properties.point_id; });
      const columns = [
        { title: "Target", key: "target" },
        { title: "Satellite", key: "satellite" },
        { title: "Instrument", key: "instrument" },
        { title: "Start (UTC)", key: "start" },
        { title: "End (UTC)", key: "end" },
        { title: "Duration (s)", key: "duration_s", format: fixed2 },
        { title: "Max. elevation (°)", key: "platform_alt", format: fixed2 }
      ];
      if (!analysis.payload.omit_solar) {
        columns.push({ title: "Solar elevation (°)", key: "solar_alt", format: fixed2 });
      }
      showResultsTable({
        title: "Point Accesses",
        columns: columns,
        rows: _.map(result.observations.features, function(feature) {
          const p = feature.properties;
          const index = _.indexOf(hashes, p.target_hash);
          return _.assign({}, p, {
            target: index >= 0 ? "Point " + ids[index] : p.target_hash,
            duration_s: (new Date(p.end) - new Date(p.start)) / 1000
          });
        }),
        filename: "point-accesses",
        note: "Click a row to jump the animation to that access.",
        onRowClick: function(row) {
          const start = Cesium.JulianDate.fromIso8601(row.start);
          viewer.clock.currentTime = Cesium.JulianDate.addSeconds(start, -60, new Cesium.JulianDate());
          viewer.clock.shouldAnimate = true;
          $("#results-dialog").modal("hide");
        }
      });
    }
  }
};
