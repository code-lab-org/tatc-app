// Parts of the data, display modes, and comparisons of results that several types
// of analyses share.

import { formatDuration } from "../index.js";
import { COVERAGE_TERMS, RESPONSE_TERMS } from "../terms.js";

// --- Data ---

export function fixed2(value) {
  return Number(value).toFixed(2);
}

export function hours(seconds) {
  return seconds === null ? null : seconds / 3600;
}

export function percent(share) {
  return share === null || share === undefined ? null : 100 * share;
}

// The columns of the event response of points (none if not assessed, by its
// summary).
export function responseColumns(summary) {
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
export function responseValues(summary, p) {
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
export function responseNote(summary, type) {
  return summary
    ? " Response is the time from an event, equally likely to begin at any time of the period, to " + RESPONSE_TERMS[type].answer + "."
    : "";
}

// The columns of the statistics of points shared by results of a type.
export function pointColumns(type) {
  return [
    { title: "Target", key: "target_hash" },
    { title: "Latitude (°)", key: "latitude_deg", format: fixed2 },
    { title: "Longitude (°)", key: "longitude_deg", format: fixed2 },
    { title: (COVERAGE_TERMS[type] || COVERAGE_TERMS.coverage).samples, key: "samples" }
  ];
}

// The rows of the statistics of points of results, with the shared columns
// (see `pointColumns`) and the values of each point's properties.
export function pointRows(result, values) {
  return _.map(result.points.features, function(feature) {
    return _.assign({
      target_hash: feature.properties.target_hash,
      latitude_deg: feature.geometry.coordinates[1],
      longitude_deg: feature.geometry.coordinates[0],
      samples: feature.properties.samples
    }, values(feature.properties));
  });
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

// The CSV file of the value of each member of the design (none if not measured,
// by the summary of results of a type): the metrics of the design (those that
// `getMetrics` lists, see `renderMemberValue`), and those without each member.
export function memberValueExtras(summary, type, getMetrics) {
  const value = summary && summary.member_value;
  if (!value) {
    return [];
  }
  const metrics = getMetrics(value);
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

// --- Display modes (see `displayModes` of analysis-types.js) ---

export function finiteValues(features, property, scale) {
  return _.filter(_.map(features, function(f) {
    const value = f.properties[property];
    return value === null || value === undefined ? NaN : value * (scale || 1);
  }), isFinite);
}

// Default ranges of a property of the points: from zero to the maximum, or
// from the minimum to the maximum.
export function rangeFromZero(property) {
  return function(features) {
    return [0, _.max(finiteValues(features, property)) || 1];
  };
}

export function rangeOfValues(property, scale) {
  return function(features) {
    const values = finiteValues(features, property, scale);
    return values.length ? [_.min(values), _.max(values)] : [0, 1];
  };
}

// The display modes of the event response of points (only of results that
// assess it).
export const RESPONSE_DISPLAY_MODES = [
  {
    value: "response", label: "Mean event response (final)", unit: "h",
    eventResponse: true, reverse: true, property: "response", scale: 1 / 3600,
    range: rangeOfValues("response", 1 / 3600)
  },
  {
    value: "max-response", label: "Longest event response (final)", unit: "h",
    eventResponse: true, reverse: true, property: "max_response", scale: 1 / 3600,
    range: rangeOfValues("max_response", 1 / 3600)
  },
  {
    value: "within-deadline", label: "Events within deadline (final)", unit: "%",
    deadline: true, property: "within_deadline", scale: 100,
    range: function() { return [0, 100]; }
  }
];

// --- Comparison of runs (see `runMetrics` of analysis-types.js) ---

// The metrics of the event response of runs (that assess it).
export const RESPONSE_METRICS = [
  { label: "Events answered by the deadline", optional: true, value: function(s) { return s.event_response && s.event_response.within_deadline; }, kind: "share" },
  { label: "Response deadline", optional: true, value: function(s) { return s.event_response && s.event_response.deadline; }, kind: "duration" },
  { label: "Mean response time", optional: true, value: function(s) { return s.event_response && s.event_response.response && s.event_response.response.mean; }, kind: "duration" },
  { label: "Median 90th percentile response time", optional: true, value: function(s) { return s.event_response && s.event_response.response_p90 && s.event_response.response_p90.median; }, kind: "duration" },
  { label: "Events answered in the period", optional: true, value: function(s) { return s.event_response && s.event_response.responded; }, kind: "share" }
];
