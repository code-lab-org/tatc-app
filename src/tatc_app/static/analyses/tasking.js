// Tasking of agile satellites: the requests for images, and how satellites turn
// to them, of the Analysis tab, and the results: the schedule of images, and
// what became of each request.

import { getAnalysisPeriod, refreshAnalysisInputs } from "../analysis-state.js";
import { histogramChart, scheduleChart } from "../charts.js";
import { design } from "../design-state.js";
import { durationUnit, formatDuration, formatShare, formatValue, showResultsTable } from "../index.js";
import { getPointsSpec } from "../region.js";
import { renderSiteEntities, targetName } from "../sites.js";
import { appendTable, distributionDetail, renderMemberValue, statTile } from "../summary.js";
import { viewer } from "../viewer.js";
import { InputError, inputNumber, optionalNumber, readMemberValue, writeMemberValue } from "./options.js";
import { memberValueExtras, timelineExtras } from "./results.js";

const STATUSES = {
  imaged: "Imaged",
  crowded: "No time for it",
  unreachable: "Out of reach"
};

// --- Inputs ---

// Tests whether to request an image of each point of the grid of the region,
// rather than of the target points of the design.
function tasksGrid() {
  return $("#tasking-requests").val() == "grid";
}

// Tests whether satellites receive requests and deliver images through the
// ground stations of the design.
function tasksThroughStations() {
  return $("#tasking-stations-enabled").is(":checked");
}

// Shows the lists of targets and stations that the inputs use.
function updateTaskingPanels() {
  $("#targets-panel").toggle(!tasksGrid());
  $("#stations-panel").toggle(tasksThroughStations());
  $("#tasking-stations-options").toggle(tasksThroughStations());
}

// Reads a number above a limit (or from it, if `inclusive`).
function readNumber(selector, name, inclusive) {
  const value = optionalNumber(selector);
  if (value === null || !(inclusive ? value >= 0 : value > 0)) {
    throw new InputError("The " + name + (inclusive ? " must not be negative." : " must be positive."));
  }
  return value;
}

// The requests for images of the target points of the design, with the times
// of their windows (hours after the start of the analysis).
function readTargets() {
  if (design.targets.length == 0) {
    throw new InputError("Add at least one target point.");
  }
  const start = getAnalysisPeriod().start.getTime();
  const time = function(hours) {
    return _.isNumber(hours) ? new Date(start + hours * 3600e3).toISOString() : null;
  };
  return _.map(design.targets, function(target, i) {
    return {
      name: targetName(target, i),
      latitude: target.latitude,
      longitude: target.longitude,
      priority: _.isNumber(target.priority) ? target.priority : 1,
      onset: time(target.onset),
      expires: time(target.expires)
    };
  });
}

function readTasking(base) {
  const acceleration = optionalNumber("#tasking-acceleration");
  if (acceleration !== null && !(acceleration > 0)) {
    throw new InputError("The acceleration must be positive (or blank).");
  }
  const maxImages = optionalNumber("#tasking-max-images");
  if (maxImages !== null && !(Number.isInteger(maxImages) && maxImages >= 1)) {
    throw new InputError("The most images in an orbit must be a whole number from 1 (or blank).");
  }
  const stations = tasksThroughStations();
  if (stations && design.stations.length == 0) {
    throw new InputError("Add at least one ground station, or do not send requests through them.");
  }
  return _.assign(base, {
    requests: tasksGrid() ? getPointsSpec() : readTargets(),
    agility: {
      max_rate: readNumber("#tasking-rate", "turn rate"),
      max_acceleration: acceleration,
      settle_time: readNumber("#tasking-settle", "time to settle", true)
    },
    dwell: readNumber("#tasking-dwell", "time to take an image"),
    order: $("#tasking-order").val(),
    max_images_per_orbit: maxImages,
    stations: stations ? design.stations : [],
    command_delay: stations ? readNumber("#tasking-command-delay", "planning time", true) * 60 : 0
  });
}

// (target points and stations are those of the design of the request)
function writeTasking(request) {
  const agility = request.agility || {};
  const text = function(value) { return _.isNil(value) ? "" : inputNumber(value); };
  $("#tasking-requests").val(_.isArray(request.requests) ? "targets" : "grid");
  $("#tasking-rate").val(text(agility.max_rate));
  $("#tasking-acceleration").val(text(agility.max_acceleration));
  $("#tasking-settle").val(inputNumber(agility.settle_time || 0));
  $("#tasking-dwell").val(inputNumber(request.dwell || 10));
  $("#tasking-order").val(request.order || "priority");
  $("#tasking-max-images").val(text(request.max_images_per_orbit));
  $("#tasking-stations-enabled").prop("checked", !_.isEmpty(request.stations));
  $("#tasking-command-delay").val(inputNumber((request.command_delay || 0) / 60));
  refreshAnalysisInputs();
}

// --- Results ---

// The metrics of the value of members (see `renderMemberValue`), and what their
// mean times are of.
function taskingValueMetrics(value) {
  const given = function(key) { return _.isNumber(value.design[key]); };
  // (the share of priority is that of requests if all have the same)
  const priorities = _.some([value.design].concat(_.map(value.members, "without")), function(m) {
    return Math.abs(m.priority_share - m.imaged) > 1e-9;
  });
  return _.filter([
    { key: "priority_share", label: "Priority imaged", kind: "share", shown: priorities },
    { key: "imaged", label: "Requests imaged", kind: "share", shown: true },
    { key: "delivered", label: "Images delivered (of requests)", kind: "share", shown: given("delivered") },
    { key: "reachable", label: "Requests within reach", kind: "share", shown: true },
    { key: "wait", label: "Mean wait for an image", kind: "duration", shown: true },
    { key: "response", label: "Mean wait for delivery", kind: "duration", shown: given("delivered") }
  ], "shown");
}
const TASKING_VALUE_NOTE = "Each row is a new schedule of every request by the others, which is not always the best, so it may even gain a little. " +
    "Mean times are of the requests that are still imaged (or delivered), so they may improve as fewer are: read them with the shares.";

function renderTaskingSummary(container, analysis, onSelect) {
  const result = analysis.result;
  const summary = result.summary;
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  const crowded = summary.reachable - summary.imaged;
  tiles.append(
    statTile("Requests imaged", formatShare(summary.completion),
      summary.imaged.toLocaleString() + " of " + summary.requests.toLocaleString()),
    statTile("Not imaged", (summary.requests - summary.imaged).toLocaleString(),
      crowded.toLocaleString() + " for lack of time · " +
      (summary.requests - summary.reachable).toLocaleString() + " out of reach")
  );
  if (summary.priorities.length > 1) {
    tiles.append(statTile("Priority imaged", formatShare(summary.priority_share), "of the total priority of requests"));
  }
  const addTimes = function(label, distribution, none) {
    const unit = distribution && durationUnit(distribution.p90);
    tiles.append(distribution
      ? statTile(label, formatDuration(distribution.mean, unit), distributionDetail(distribution, unit))
      : statTile(label, "–", none));
  };
  addTimes("Mean wait for an image", summary.wait, "no request is imaged");
  if (_.isNumber(summary.delivered)) {
    addTimes("Mean wait for delivery", summary.response, "no image is delivered");
    tiles.append(statTile("Images delivered", summary.delivered.toLocaleString(),
      "of " + summary.imaged.toLocaleString() + ", by the end of the period"));
  }
  if (_.isNumber(summary.slew_time)) {
    tiles.append(statTile("Mean turn to a target", formatDuration(summary.slew_time)));
  }

  const names = _.map(result.requests.features, "properties.name");
  const opportunities = result.opportunities;
  const epoch = new Date(result.timeline.epoch).getTime();
  const charts = $("<div>").addClass("summary-charts").appendTo(root);
  charts.append(scheduleChart(_.map(summary.satellites, function(s) {
    const member = _.indexOf(opportunities.members, s.satellite);
    return {
      name: s.satellite,
      opportunities: _.filter(_.map(opportunities.start, function(start, k) {
        return opportunities.member[k] === member ? [start, opportunities.end[k]] : null;
      })),
      images: _.map(_.filter(result.images, { satellite: s.satellite }), function(image) {
        return {
          start: (new Date(image.start).getTime() - epoch) / 1000,
          end: (new Date(image.end).getTime() - epoch) / 1000,
          label: names[image.request],
          detail: formatValue(image.off_nadir) + "° from nadir, after a turn of " + formatValue(image.slew_angle) + "°",
          image: image
        };
      })
    };
  }), summary.duration, function(image) { onSelect(image.image.start); }));
  if (summary.wait_histogram) {
    charts.append(histogramChart(summary.wait_histogram, "Wait for an image",
      "From when a request may be imaged to the end of its image", "Wait", { of: "images" }));
  }

  if (summary.priorities.length > 1) {
    root.append($("<div>").addClass("summary-section-title").text("Requests by priority"));
    appendTable(root, ["Priority", "Requests", "Within reach", "Imaged", "Share imaged", "Mean wait"],
      _.map(summary.priorities, function(p) {
        return [
          formatValue(p.priority), p.requests.toLocaleString(), p.reachable.toLocaleString(), p.imaged.toLocaleString(),
          formatShare(p.imaged / p.requests), _.isNumber(p.wait) ? formatDuration(p.wait) : "–"
        ];
      }));
  }
  root.append($("<div>").addClass("summary-section-title").text("Work of each satellite"));
  const angle = function(value) { return _.isNumber(value) ? formatValue(value) + "°" : "–"; };
  appendTable(root, ["Satellite", "Images", "Opportunities", "Time imaging", "Time turning", "Mean turn", "Mean angle from nadir"],
    _.map(summary.satellites, function(s) {
      return [
        s.satellite, s.images.toLocaleString(), s.opportunities.toLocaleString(), formatDuration(s.imaging_time),
        formatDuration(s.slew_time), angle(s.slew_angle), angle(s.off_nadir)
      ];
    }));
  if (summary.member_value) {
    renderMemberValue(root, summary.member_value, taskingValueMetrics(summary.member_value), TASKING_VALUE_NOTE);
  }
  root.append($("<p>").addClass("small text-muted mb-0").text(
    "Each request is scheduled in order, at the earliest time that leaves room for those before it. The schedule knows every " +
    "request in advance, even those that begin later, so a satellite that learns of them as they come may do worse. " +
    "As images are as early as they can be, many are near the edge of the field of regard."
  ));
}

// Shows the schedule and the requests of results.
function showTaskingData(analysis, onCompare) {
  const result = analysis.result;
  const images = _.keyBy(result.images, "request");
  const stations = result.stations.length > 0;
  const fixed = function(digits) { return function(value) { return Number(value).toFixed(digits); }; };
  const jump = function(iso) {
    const time = Cesium.JulianDate.addSeconds(Cesium.JulianDate.fromIso8601(iso), -30, new Cesium.JulianDate());
    if (Cesium.JulianDate.greaterThan(time, viewer.clock.stopTime)) {
      return;
    }
    viewer.clock.currentTime = time;
    viewer.clock.shouldAnimate = true;
    $("#results-dialog").modal("hide");
  };
  const names = _.map(result.requests.features, "properties.name");
  showResultsTable({
    title: "Schedule of Images",
    columns: [
      { title: "Request", key: "request" },
      { title: "Latitude (°)", key: "latitude_deg", format: fixed(2) },
      { title: "Longitude (°)", key: "longitude_deg", format: fixed(2) },
      { title: "Priority", key: "priority" },
      { title: "Outcome", key: "outcome" },
      { title: "Opportunities", key: "opportunities" },
      { title: "Satellite", key: "satellite" },
      { title: "Instrument", key: "instrument" },
      { title: "Image (UTC)", key: "image_utc" },
      { title: "Wait (h)", key: "wait_h", format: fixed(2) },
      { title: "From nadir (°)", key: "off_nadir_deg", format: fixed(1) },
      { title: "Turn (°)", key: "turn_deg", format: fixed(1) }
    ].concat(stations ? [
      { title: "Commanded (UTC)", key: "commanded_utc" },
      { title: "Delivered (UTC)", key: "delivered_utc" },
      { title: "Wait for delivery (h)", key: "response_h", format: fixed(2) }
    ] : []),
    rows: _.map(result.requests.features, function(feature, i) {
      const p = feature.properties;
      const image = images[i] || {};
      const since = function(time) { return time ? (new Date(time) - new Date(p.onset)) / 3600e3 : null; };
      return {
        request: p.name,
        latitude_deg: feature.geometry.coordinates[1],
        longitude_deg: feature.geometry.coordinates[0],
        priority: p.priority,
        outcome: STATUSES[p.status],
        opportunities: p.opportunities,
        satellite: image.satellite,
        instrument: image.instrument,
        image_utc: image.start,
        wait_h: since(image.end),
        off_nadir_deg: image.off_nadir,
        turn_deg: image.slew_angle,
        commanded_utc: image.commanded,
        delivered_utc: image.delivered,
        response_h: since(image.delivered)
      };
    }),
    filename: "tasking-requests",
    note: "Click a request (or its image in the schedule) to jump to its image, within the animation.",
    summary: function(container) { renderTaskingSummary(container, analysis, jump); },
    onCompare: onCompare,
    extras: timelineExtras(_.assign({}, result.opportunities, { targets: names }),
      "Opportunities CSV", "tasking-opportunities.csv", "request").concat(memberValueExtras(result.summary, "tasking", taskingValueMetrics)),
    onRowClick: function(row) {
      if (row.image_utc) {
        jump(row.image_utc);
      }
    }
  });
}

// Sets up this module once the page has loaded (see main.js).
function setupTasking() {
  $("#tasking-requests, #tasking-stations-enabled").change(function() {
    refreshAnalysisInputs();
    renderSiteEntities();
  });
}

// --- Analysis type ---

export const TASKING = {
  label: "Tasking of Agile Satellites",
  description: "Schedule of images of requested targets by satellites that turn to point at one at a time, within the field of " +
    "regard of the first checked instrument of each. Shows the images each satellite takes, and the requests left out.",
  region: tasksGrid,
  grid: true,
  endpoint: "/analyze/tasking",
  readInputs: function(base) {
    return _.assign(readTasking(base), { member_value: readMemberValue() });
  },
  writeInputs: function(request) {
    writeTasking(request);
    writeMemberValue(request.member_value);
  },
  showData: showTaskingData,
  runMetrics: {
    rows: [
      { label: "Requests imaged", value: function(s) { return s.completion; }, kind: "share" },
      { label: "Priority imaged", value: function(s) { return s.priority_share; }, kind: "share" },
      { label: "Requests", value: function(s) { return s.requests; }, kind: "count" },
      { label: "Requests within reach", value: function(s) { return s.reachable; }, kind: "count" },
      { label: "Images", value: function(s) { return s.imaged; }, kind: "count" },
      { label: "Mean wait for an image", value: function(s) { return s.wait && s.wait.mean; }, kind: "duration" },
      { label: "90th percentile wait for an image", value: function(s) { return s.wait && s.wait.p90; }, kind: "duration" },
      { label: "Images delivered", optional: true, value: function(s) { return s.delivered; }, kind: "count" },
      { label: "Mean wait for delivery", optional: true, value: function(s) { return s.response && s.response.mean; }, kind: "duration" },
      { label: "Mean turn to a target", value: function(s) { return s.slew_time; }, kind: "duration" },
      { label: "Satellites", value: function(s) { return s.satellites.length; }, kind: "count" },
      { label: "Analysis period", value: function(s) { return s.duration; }, kind: "duration" }
    ]
  },
  // the target points are requests, with a name, priority, and window
  targets: "requests",
  mapSites: function() {
    // (as in the animation)
    return { stations: tasksThroughStations() ? "#c9b8ff" : null, targets: !tasksGrid() };
  },
  legend: "#tasking-legend",
  updateLegend: function(result) {
    $("#tasking-legend-stations").toggle(result.stations.length > 0);
  },
  updatePanels: updateTaskingPanels,
  setup: setupTasking
};
