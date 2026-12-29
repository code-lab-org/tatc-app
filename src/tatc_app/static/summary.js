// Parts of the summaries of results of analyses (`summary` of their results, see
// the server's `analysis/metrics.py`), which the modules of the types of analyses
// put together: headline statistics, tables, the event response, and the value of
// each member.

import { histogramChart } from "./charts.js";
import { durationUnit, formatDuration, formatShare, formatValue, formatVolume } from "./index.js";

// A stat tile: a label, a value, and an optional detail line.
export function statTile(label, value, detail) {
  return $("<div>").addClass("summary-tile").append(
    $("<div>").addClass("summary-tile-label").text(label),
    $("<div>").addClass("summary-tile-value").text(value),
    detail ? $("<div>").addClass("summary-tile-detail").text(detail) : null
  );
}

export function distributionDetail(distribution, unit) {
  return "median " + formatDuration(distribution.median, unit) +
    " · 90th percentile " + formatDuration(distribution.p90, unit);
}

export function weightingNote(summary) {
  return summary.weighting == "area"
    ? "Shares and statistics weight each of the " + summary.points.toLocaleString() +
      " points by the area it represents (points equally spaced in latitude and longitude crowd toward the poles)."
    : "Shares and statistics weight each of the " + summary.points.toLocaleString() + " points equally.";
}

// Renders a table (of texts) in a container that scrolls if long.
export function appendTable(container, header, rows) {
  $("<div>").addClass("summary-stations").appendTo(container).append(
    $("<table>").addClass("table table-sm small mb-0").append(
      $("<thead>").append($("<tr>").append(_.map(header, function(text) { return $("<th>").text(text); }))),
      $("<tbody>").append(_.map(rows, function(row) {
        return $("<tr>").append(_.map(row, function(text) { return $("<td>").text(text); }));
      }))
    )
  );
}

// Renders the summary of event response (`event_response` of a coverage or
// latency summary) in a container, by the terms of its analysis (see
// `RESPONSE_TERMS`).
export function renderResponseSummary(container, response, terms) {
  container.append($("<div>").addClass("summary-section-title").text("Event response time"));
  container.append($("<div>").addClass("summary-section-note").text(
    "Time from an event to " + terms.answer + " of its place, for events equally likely to begin " +
    "at any time of the period. Times are of the events answered within the period. " + terms.detail
  ));
  const tiles = $("<div>").addClass("summary-tiles").appendTo(container);
  if (response.deadline) {
    tiles.append(statTile("Within " + formatDuration(response.deadline), formatShare(response.within_deadline),
      "of all events answered by the deadline"));
  }
  if (response.response) {
    const unit = durationUnit(response.response.p90);
    tiles.append(statTile("Mean response time", formatDuration(response.response.mean, unit),
      "points' " + distributionDetail(response.response, unit)));
  } else {
    tiles.append(statTile("Mean response time", "–", "no event is answered"));
  }
  if (response.response_p90) {
    tiles.append(statTile("90th percentile response", formatDuration(response.response_p90.median),
      "median of points"));
  }
  if (response.max_response) {
    tiles.append(statTile("Longest response", formatDuration(response.max_response.max),
      "median of points " + formatDuration(response.max_response.median)));
  }
  tiles.append(statTile("Events answered", formatShare(response.responded),
    "the rest begin too late in the period, or where none are"));
  if (response.response_histogram) {
    $("<div>").addClass("summary-charts").appendTo(container).append(
      histogramChart(response.response_histogram, "Mean response time",
        "Points with an event answered", "Mean response")
    );
  }
}

const MEMBER_KINDS = {
  satellite: "Satellite",
  constellation: "Constellation",
  ground_station: "Ground station",
  relay: "Relay"
};

// Formats the change of a metric of the design without a member.
function formatChange(metric, design, without) {
  if (!_.isNumber(without)) {
    return _.isNumber(design) ? "none left" : "–";
  }
  if (!_.isNumber(design)) {
    return "–";
  }
  const change = without - design;
  const sign = change > 0 ? "+" : "−";
  if (metric.kind == "share") {
    // (in percentage points, less than the precision shown being no change)
    return Math.abs(change) < 5e-5 ? "0" : sign + formatValue(100 * Math.abs(change)) + " pts";
  }
  if (metric.kind == "volume" || metric.kind == "number") {
    const text = (metric.kind == "volume" ? formatVolume : formatValue)(Math.abs(change));
    return text == "0" || Math.abs(change) <= 5e-5 * design ? "0" : sign + text;
  }
  return Math.abs(change) < 0.5 ? "0" : sign + formatDuration(Math.abs(change));
}

// Renders a table of the value of each member of a design (`member_value` of a
// summary) in a container, from the largest loss: by the first metric that any
// member changes, then the next.
// `metrics` are those that the results give, by which to compare a design with and
// without them: of each, its key in the results, its label, and its kind (a share,
// volume, or number, of which more is better, or a duration, of which less is). They
// are in the order to rank members by: any deadline first, then shares before the
// mean times, which depend on them. `note` tells what the mean times are of, if not
// of points.
export function renderMemberValue(container, value, metrics, note) {
  container.append(
    $("<div>").addClass("summary-section-title").text("Value of each member"),
    $("<div>").addClass("summary-section-note").text(
      "How the results change without each member, one at a time, from the largest loss of the first column (then of the next). " +
      "Members that can stand in for each other each show little value, although losing both may cost much. " +
      (note ||
        "Mean times are of the points that still have a value, so they may improve as the region covered shrinks: read them with the shares.")
    )
  );
  // the loss of a metric without a member (all of it, if there is none left)
  const loss = function(metric) {
    return function(member) {
      const without = member.without[metric.key];
      const design = value.design[metric.key];
      if (!_.isNumber(without)) {
        return _.isNumber(design) ? Infinity : 0;
      }
      // (to about the precision shown)
      if (metric.kind == "volume" || metric.kind == "number") {
        return design > 0 ? _.round((design - without) / design, 4) : 0;
      }
      return metric.kind == "share" ? _.round(design - without, 4) : _.round(without - design);
    };
  };
  const members = _.orderBy(value.members, _.map(metrics, loss), _.map(metrics, _.constant("desc")));
  const cells = function(texts) {
    return _.map(texts, function(text) { return $("<td>").text(text); });
  };
  $("<div>").addClass("summary-stations summary-member-value").appendTo(container).append(
    $("<table>").addClass("table table-sm small mb-0").append(
      $("<thead>").append($("<tr>").append(_.map(["Without", "Kind"].concat(_.map(metrics, "label")), function(text) {
        return $("<th>").text(text);
      }))),
      $("<tbody>").append(
        $("<tr>").addClass("font-weight-bold").append(cells(["Whole design", ""].concat(_.map(metrics, function(m) {
          const design = value.design[m.key];
          const formats = { share: formatShare, volume: formatVolume, number: formatValue, duration: formatDuration };
          return _.isNumber(design) ? formats[m.kind](design) : "–";
        })))),
        _.map(members, function(member) {
          const kind = MEMBER_KINDS[member.kind] +
            (member.kind == "constellation" ? " of " + member.satellites : "");
          return $("<tr>").append(cells([member.name, kind].concat(_.map(metrics, function(m) {
            return formatChange(m, value.design[m.key], member.without[m.key]);
          }))));
        })
      )
    )
  );
}
