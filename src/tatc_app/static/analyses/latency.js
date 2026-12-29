// Latency of data from their observation to their downlink at ground stations.

import { coverageChart, histogramChart } from "../charts.js";
import { design } from "../design-state.js";
import { durationUnit, formatDuration, formatShare, formatValue, formatVolume, showResultsTable } from "../index.js";
import { appendTable, distributionDetail, renderMemberValue, renderResponseSummary, statTile, weightingNote } from "../summary.js";
import { COVERAGE_TERMS, RESPONSE_TERMS } from "../terms.js";
import { InputError, inputNumber, readAmount, readEventResponse, readGrid, readMemberValue, writeEventResponse, writeMemberValue } from "./options.js";
import { fixed2, hours, memberValueExtras, pointColumns, pointRows, rangeOfValues, RESPONSE_DISPLAY_MODES, RESPONSE_METRICS, responseColumns, responseNote, responseValues, timelineExtras } from "./results.js";

// --- Inputs ---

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

// --- Results ---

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

// The metrics of the value of members (see `renderMemberValue`).
function latencyValueMetrics(value) {
  const given = function(key) { return _.isNumber(value.design[key]); };
  return _.filter([
    { key: "within_deadline", label: "Events answered by the deadline", kind: "share", shown: given("within_deadline") },
    { key: "downlinked", label: "Region downlinked", kind: "share", shown: true },
    { key: "volume", label: "Data delivered", kind: "volume", shown: given("volume") },
    { key: "responded", label: "Events answered", kind: "share", shown: given("responded") },
    { key: "response", label: "Mean response time", kind: "duration", shown: given("responded") },
    { key: "latency", label: "Mean latency", kind: "duration", shown: true }
  ], "shown");
}

// Renders a table of the contacts with each ground station (`stations` of a
// latency summary) in a container, from the longest time in contact.
function renderStationContacts(container, stations, title, column) {
  container.append(
    $("<div>").addClass("summary-section-title").text(title),
    $("<div>").addClass("summary-section-note").text(
      "Time in contact adds up the contacts of every satellite, including those at once. Gaps are times without any contact: " +
      "the longest includes from the start and to the end of the period, and the mean is of those between contacts."
    )
  );
  const duration = function(seconds) {
    return seconds === null || seconds === undefined ? "–" : formatDuration(seconds);
  };
  const header = [column, "Contacts", "Time in contact", "Mean duration", "Mean gap", "Longest gap"];
  appendTable(container, header, _.map(_.orderBy(stations, "duration", "desc"), function(s) {
    return [
      s.name, s.contacts.toLocaleString(), duration(s.duration), duration(s.mean_duration),
      duration(s.mean_gap), duration(s.longest_gap)
    ];
  }));
}

// Renders the summary of the flow of data (`data_flow` of a latency summary) in
// a container.
function renderDataFlow(container, flow) {
  container.append(
    $("<div>").addClass("summary-section-title").text("Data volumes"),
    $("<div>").addClass("summary-section-note").text(
      "Data generated are delivered, still stored onboard at the end, or lost, if generated while the storage is full. " +
      "Latency is of the observations whose data are delivered. Data are sent from the start of a contact, oldest first, " +
      "while without data volumes, data stored before a contact count as delivered in its middle."
    )
  );
  const share = function(volume) { return flow.generated > 0 ? formatShare(volume / flow.generated) + " of the data generated" : ""; };
  const tiles = $("<div>").addClass("summary-tiles").appendTo(container);
  tiles.append(
    statTile("Data delivered", formatVolume(flow.delivered), share(flow.delivered)),
    statTile("Data lost", formatVolume(flow.lost), share(flow.lost)),
    statTile("Stored at the end", formatVolume(flow.stored), share(flow.stored))
  );
  const max = _.max(flow.curve.volumes);
  if (max > 0) {
    // (in the unit of its largest value, for round ticks)
    const unit = Math.pow(1000, Math.floor(Math.log10(max / 8) / 3)) * 8;
    $("<div>").addClass("summary-charts").appendTo(container).append(coverageChart(
      { times: flow.curve.times, shares: _.map(flow.curve.volumes, function(v) { return v / unit; }) },
      COVERAGE_TERMS.storage,
      { max: max / unit, format: function(v) { return formatVolume(v * unit, max); } }
    ));
  }
  appendTable(container,
    ["Satellite", "Generated", "Delivered", "Lost", "Stored at the end", "Most stored", "Storage"],
    _.map(_.orderBy(flow.satellites, ["lost", "stored"], ["desc", "desc"]), function(s) {
      return [s.name].concat(_.map([s.generated, s.delivered, s.lost, s.stored, s.peak_stored], function(v) {
        return formatVolume(v);
      }), s.storage ? formatVolume(s.storage) : "no limit");
    }));
  appendTable(container,
    ["Receiver", "Data received", "Antennas", "Antenna time used"],
    _.map(_.orderBy(flow.receivers, "volume", "desc"), function(r) {
      return [r.name, formatVolume(r.volume), r.antennas || "no limit", _.isNumber(r.busy) ? formatShare(r.busy) : "–"];
    }));
}

// Adds the tiles of how data reach the ground, of a latency summary with
// relays or crosslinks.
function appendRouteTiles(tiles, summary) {
  const routes = summary.routes;
  const none = routes.downlinked == 0;
  if (summary.relays) {
    tiles.append(statTile("Through relays", none ? "–" : formatShare(routes.relayed), "of the observations downlinked"));
  }
  if (routes.linked_pairs !== null && routes.linked_pairs !== undefined) {
    let detail = "of the observations downlinked";
    if (routes.linked_pairs == 0) {
      detail = "no satellites have a crosslink";
    } else if (routes.max_hops) {
      detail += " · mean " + formatValue(routes.mean_hops) + ", at most " + routes.max_hops +
        (routes.max_hops == 1 ? " crosslink" : " crosslinks");
    }
    tiles.append(statTile("Through crosslinks", none ? "–" : formatShare(routes.crosslinked), detail));
  }
}

// Renders the summary of latency results in a container.
function renderLatencySummary(container, summary) {
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  tiles.append(statTile("Region downlinked", formatShare(summary.downlinked),
    "with an observation downlinked in the period"));
  if (summary.latency) {
    const unit = durationUnit(summary.latency.p90);
    tiles.append(statTile("Mean latency", formatDuration(summary.latency.mean, unit),
      distributionDetail(summary.latency, unit)));
  } else {
    tiles.append(statTile("Mean latency", "–", "no observation is downlinked"));
  }
  if (summary.routes) {
    appendRouteTiles(tiles, summary);
  }
  if (!summary.stations || summary.stations.length) {
    tiles.append(statTile("Contacts", summary.contacts.toLocaleString(),
      summary.contact_duration === null || summary.contact_duration === undefined
        ? "with ground stations"
        : "with ground stations · mean duration " + formatDuration(summary.contact_duration)));
  }
  if (summary.latency_histogram) {
    $("<div>").addClass("summary-charts").appendTo(root).append(
      histogramChart(summary.latency_histogram, "Mean latency",
        "Points with a downlinked observation", "Mean latency")
    );
  }
  if (summary.stations && summary.stations.length) {
    renderStationContacts(root, summary.stations, "Ground station contacts", "Station");
  }
  if (summary.relays) {
    renderStationContacts(root, summary.relays, "Relay contacts", "Relay");
  }
  if (summary.data_flow) {
    renderDataFlow(root, summary.data_flow);
  }
  if (summary.event_response) {
    renderResponseSummary(root, summary.event_response, RESPONSE_TERMS.latency);
  }
  if (summary.member_value) {
    renderMemberValue(root, summary.member_value, latencyValueMetrics(summary.member_value));
  }
  root.append($("<p>").addClass("small text-muted mb-0").text(weightingNote(summary)));
}

// --- Analysis type ---

export const LATENCY = {
  label: "Data Latency (Ground Stations)",
  description: "Latency from the observation of each point to its downlink at a ground station, directly or " +
    "through relays and crosslinks. Animates these links and observations awaiting downlink.",
  region: true,
  grid: true,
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
        memberValueExtras(result.summary, "latency", latencyValueMetrics),
        timelineExtras(result.contacts, "Contacts CSV", "latency-contacts.csv", "ground_station"),
        timelineExtras(result.relay_contacts, "Relay contacts CSV", "latency-relay-contacts.csv", "relay_satellite"),
        timelineExtras(result.links, "Links CSV", "latency-links.csv", "ground_station"),
        timelineExtras(result.relay_links, "Relay links CSV", "latency-relay-links.csv", "relay_satellite"),
        timelineExtras(result.crosslinks, "Crosslinks CSV", "latency-crosslinks.csv", "crosslink_satellite")
      )
    });
  },
  displayModes: [
    {
      value: "pending", label: "Observations awaiting downlink (animated)", unit: "",
      reverse: true,
      range: function(features, analysis, layer) { return [0, Math.max(1, layer.maxPending())]; },
      pointValue: function(i, t, layer) { return layer.countPending(i, t); }
    },
    {
      value: "latency", label: "Mean data latency (final)", unit: "h",
      reverse: true, property: "latency", scale: 1 / 3600,
      range: rangeOfValues("latency", 1 / 3600)
    },
    ...RESPONSE_DISPLAY_MODES
  ],
  runMetrics: {
    rows: [
      { label: "Region downlinked", value: function(s) { return s.downlinked; }, kind: "share" },
      { label: "Mean latency", value: function(s) { return s.latency && s.latency.mean; }, kind: "duration" },
      { label: "Median latency", value: function(s) { return s.latency && s.latency.median; }, kind: "duration" },
      { label: "90th percentile latency", value: function(s) { return s.latency && s.latency.p90; }, kind: "duration" },
      { label: "Ground stations", optional: true, value: function(s) { return s.stations && s.stations.length; }, kind: "count" },
      { label: "Contacts", value: function(s) { return s.contacts; }, kind: "count" },
      { label: "Relays", optional: true, value: function(s) { return s.relays && s.relays.length; }, kind: "count" },
      { label: "Downlinked through relays", optional: true, value: function(s) { return s.routes && s.routes.relayed; }, kind: "share" },
      { label: "Downlinked through crosslinks", optional: true, value: function(s) { return s.routes && s.routes.crosslinked; }, kind: "share" },
      { label: "Data delivered", optional: true, value: function(s) { return s.data_flow && s.data_flow.delivered; }, kind: "volume" },
      { label: "Data lost", optional: true, value: function(s) { return s.data_flow && s.data_flow.lost; }, kind: "volume" },
      { label: "Mean contact duration", value: function(s) { return s.contact_duration; }, kind: "duration" },
      ...RESPONSE_METRICS,
      { label: "Points", value: function(s) { return s.points; }, kind: "count" }
    ]
  },
  mapSites: function() {
    return { stations: "#ffd166", relays: true };
  },
  setup: function() {
    $("#crosslinks-enabled").change(function() {
      $("#crosslinks-options").toggle($(this).is(":checked"));
    });
    $("#data-flow-enabled").change(function() {
      $("#data-flow-options").toggle($(this).is(":checked"));
    });
  }
};
