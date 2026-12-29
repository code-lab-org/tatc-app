// Matchups of satellites with surface networks, weather radars, and aircraft:
// the networks of the catalog, and the aircraft and radars of the design, of the
// Analysis tab, and the results: when satellites observe the same places.
//
// The aircraft and radars (`design.platforms`) are part of the design, as are
// its target points, which may be sites too (see sites.js).

import { getAnalysisPeriod, getAnalysisType, refreshAnalysisInputs } from "../analysis-state.js";
import { histogramChart } from "../charts.js";
import { design, onDesignChange, saveDesign } from "../design-state.js";
import { durationUnit, formatDuration, formatError, formatKilometers, formatShare, formatValue, onSignedIn, removeSelected, renderSelectableList, showResultsTable, uniqueName } from "../index.js";
import { getRegionMask } from "../region.js";
import { AIRCRAFT_FIELDS, createAircraft, createRadar, RADAR_FIELDS, renderFields } from "../schemas.js";
import { renderSiteEntities, targetName } from "../sites.js";
import { appendTable, distributionDetail, renderMemberValue, statTile } from "../summary.js";
import { viewer } from "../viewer.js";
import { InputError, inputNumber, optionalNumber, readMemberValue, writeMemberValue } from "./options.js";
import { finiteValues, fixed2, memberValueExtras, rangeFromZero, rangeOfValues } from "./results.js";

// --- Networks of the catalog ---

let networks = null; // of the catalog, once loaded
let loading = false;
// the identifiers of the networks checked (kept while the catalog loads), and
// the stations of those limited to some, as by the request of a saved run
let checkedNetworks = [];
let networkMembers = {};

function renderNetworks() {
  const list = $("#matchups-networks").empty();
  _.forEach({ radar: "Weather radars", site: "Surface stations" }, function(title, kind) {
    list.append($("<div>").addClass("text-muted").text(title));
    _.forEach(_.filter(networks, { kind: kind }), function(network) {
      const id = "matchups-network-" + network.id;
      list.append($("<div>").addClass("form-check").attr("title", network.selection + " As of " + network.as_of + ".").append(
        $("<input type='checkbox'>").addClass("form-check-input").attr("id", id).val(network.id)
          .prop("checked", _.includes(checkedNetworks, network.id)),
        $("<label>").addClass("form-check-label").attr("for", id).text(network.name).append(
          $("<span>").addClass("text-muted").text(" (" + network.stations.toLocaleString() + ")")
        )
      ));
    });
  });
}

function loadNetworks() {
  if (networks || loading) {
    return;
  }
  loading = true;
  const list = $("#matchups-networks").text("Loading the catalog…");
  $.getJSON("/catalog/surface-networks").done(function(result) {
    networks = result;
    renderNetworks();
  }).fail(function(xhr) {
    list.empty().append($("<span>").addClass("text-danger").text(formatError(xhr)));
  }).always(function() {
    loading = false;
  });
}

// Tests whether the stations of networks are limited to the region.
function matchesRegion() {
  return checkedNetworks.length > 0 && $("#matchups-region-enabled").is(":checked");
}

// Tests whether the target points of the design are sites to match.
function matchesTargets() {
  return $("#matchups-targets-enabled").is(":checked");
}

// Shows the inputs of matchups that the others use.
function updateMatchupPanels() {
  loadNetworks();
  $("#targets-panel").toggle(matchesTargets());
  $("#matchups-region-group").toggle(checkedNetworks.length > 0);
  const kinds = _.map(design.platforms, "type");
  const radars = _.includes(kinds, "radar") ||
    _.some(networks, function(network) { return network.kind == "radar" && _.includes(checkedNetworks, network.id); });
  $("#matchups-radar-group").toggle(radars);
  $("#matchups-difference-group").toggle(_.includes(kinds, "aircraft"));
}

// --- Aircraft and radars of the design ---

let selectedPlatform = -1;

function describePlatform(platform) {
  return platform.type == "aircraft"
    ? "(" + platform.waypoints.length + " waypoints, from " + formatValue(platform.start) + " h)"
    : "(" + Number(platform.latitude).toFixed(2) + "°, " + Number(platform.longitude).toFixed(2) + "°)";
}

function renderPlatforms() {
  renderSelectableList($("#platforms"), design.platforms, selectedPlatform, {
    buttons: "#platform-edit, #platform-delete",
    renderItem: function(platform) {
      return [
        $("<i>").addClass("fas mr-2").addClass(platform.type == "aircraft" ? "fa-plane" : "fa-satellite-dish"),
        $("<span>").text(platform.name),
        $("<span>").addClass("ml-2 text-muted").text(describePlatform(platform))
      ];
    },
    onSelect: function(i) {
      selectedPlatform = i;
      renderPlatforms();
    },
    onOpen: function(i) {
      selectedPlatform = i;
      openPlatformDialog();
    }
  });
  if (getAnalysisType() == "matchups") {
    updateMatchupPanels();
  }
  renderSiteEntities();
}

function openPlatformDialog() {
  const platform = design.platforms[selectedPlatform];
  if (!platform) {
    return;
  }
  const aircraft = platform.type == "aircraft";
  $("#platform-dialog-title").text(aircraft ? "Edit Aircraft" : "Edit Weather Radar");
  renderFields($("#platform-dialog-fields"), aircraft ? AIRCRAFT_FIELDS : RADAR_FIELDS, platform, function() {
    renderPlatforms();
    saveDesign();
  });
  $("#platform-dialog").modal("show");
}

function addPlatform(platform) {
  design.platforms.push(platform);
  selectedPlatform = design.platforms.length - 1;
  renderPlatforms();
  saveDesign();
  openPlatformDialog();
}

function platformNames() {
  return _.map(design.platforms, "name");
}

// --- Inputs ---

function readFlight(platform) {
  if (platform.waypoints.length < 2) {
    throw new InputError("The flight of " + platform.name + " needs at least two waypoints.");
  }
  return _.assign(_.pick(platform, ["name", "ground_speed", "altitude", "swath_width"]), {
    waypoints: _.map(platform.waypoints, function(point) { return _.pick(point, ["latitude", "longitude"]); }),
    start: new Date(getAnalysisPeriod().start.getTime() + platform.start * 3600e3).toISOString()
  });
}

function readMatchups(base) {
  const difference = optionalNumber("#matchups-difference");
  const height = optionalNumber("#matchups-radar-height");
  if (!(difference !== null && difference >= 0 && difference <= 1440)) {
    throw new InputError("The time difference must be from 0 to 1440 minutes.");
  }
  if (!(height !== null && height >= 0 && height <= 30)) {
    throw new InputError("The radar height must be from 0 to 30 km.");
  }
  if (matchesTargets() && design.targets.length == 0) {
    throw new InputError("Add at least one target point, or do not include them.");
  }
  if (checkedNetworks.length == 0 && !matchesTargets() && design.platforms.length == 0) {
    throw new InputError("Check a network, include the target points, or add an aircraft or radar.");
  }
  return _.assign(base, {
    networks: _.map(checkedNetworks, function(id) {
      return { id: id, members: networkMembers[id] || null };
    }),
    region: matchesRegion() ? getRegionMask() : null,
    sites: matchesTargets() ? _.map(design.targets, function(target, i) {
      return { name: targetName(target, i), latitude: target.latitude, longitude: target.longitude };
    }) : [],
    radars: _.map(_.filter(design.platforms, { type: "radar" }), function(radar) { return _.omit(radar, "type"); }),
    flights: _.map(_.filter(design.platforms, { type: "aircraft" }), readFlight),
    radar_height: height * 1000,
    max_time_difference: difference * 60
  });
}

// (target points, aircraft, and radars are those of the design of the request)
function writeMatchups(request) {
  checkedNetworks = _.map(request.networks, "id");
  networkMembers = _.mapValues(_.keyBy(request.networks, "id"), "members");
  if (networks) {
    renderNetworks();
  }
  $("#matchups-region-enabled").prop("checked", Boolean(request.region));
  $("#matchups-targets-enabled").prop("checked", !_.isEmpty(request.sites));
  $("#matchups-radar-height").val(inputNumber(_.defaultTo(request.radar_height, 3000) / 1000));
  $("#matchups-difference").val(inputNumber(_.defaultTo(request.max_time_difference, 3600) / 60));
  refreshAnalysisInputs();
}

// --- Results ---

// The metrics of the value of members (see `renderMemberValue`), and what their
// mean times are of.
function matchupValueMetrics(value) {
  const given = function(key) { return _.isNumber(value.design[key]); };
  return _.filter([
    { key: "matched_sites", label: "Sites matched", kind: "share", shown: given("matched_sites") },
    { key: "matched_radars", label: "Radars matched", kind: "share", shown: given("matched_radars") },
    { key: "flight_share", label: "Flight paths matched", kind: "share", shown: given("flight_share") },
    { key: "site_matchups_per_day", label: "Matchups of each site per day", kind: "number", shown: given("matched_sites") },
    { key: "radar_matchups_per_day", label: "Matchups of each radar per day", kind: "number", shown: given("matched_radars") },
    { key: "flight_matchups", label: "Matchups with aircraft", kind: "number", shown: given("flight_share") },
    { key: "site_interval", label: "Mean time between matchups of a site", kind: "duration", shown: given("matched_sites") }
  ], "shown");
}
const MATCHUP_VALUE_NOTE = "Mean times are of the sites that still have several matchups, so they may improve as fewer do: read them with the shares.";

const KINDS = { site: "Site", radar: "Radar", flight: "Aircraft" };

function formatOptional(value, format) {
  return _.isNumber(value) ? format(value) : "–";
}

function percentOf(count, total) {
  return total ? formatShare(count / total) : "–";
}

// All of the matchups with flights, with the flight of each.
function flightMatchups(result) {
  return _.flatMap(result.flights, function(flight) {
    return _.map(flight.matchups, function(matchup) { return _.assign({ flight: flight.name }, matchup); });
  });
}

function shortTime(iso) {
  return iso.substring(0, 16).replace("T", " ");
}

function renderMatchupSummary(container, result) {
  const summary = result.summary;
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  if (summary.sites > 0) {
    const interval = summary.site_interval;
    const unit = interval && durationUnit(interval.p90);
    tiles.append(
      statTile("Sites matched", percentOf(summary.matched_sites, summary.sites),
        summary.matched_sites.toLocaleString() + " of " + summary.sites.toLocaleString()),
      statTile("Matchups of each site", formatValue(summary.site_matchups_per_day) + " a day",
        summary.site_matchups.toLocaleString() + " in all"),
      interval
        ? statTile("Mean time between matchups", formatDuration(interval.mean, unit), distributionDetail(interval, unit))
        : statTile("Mean time between matchups", "–", "no site has two")
    );
  }
  if (summary.radars > 0) {
    tiles.append(
      statTile("Radars matched", percentOf(summary.matched_radars, summary.radars),
        summary.matched_radars.toLocaleString() + " of " + summary.radars.toLocaleString() +
        (summary.blind_radars ? " · " + summary.blind_radars.toLocaleString() + " cannot see the radar height" : "")),
      statTile("Matchups of each radar", formatValue(summary.radar_matchups_per_day) + " a day",
        formatOptional(summary.radar_share, formatShare) + " of its coverage in each, on average")
    );
  }
  if (summary.flights > 0) {
    tiles.append(
      statTile("Matchups with aircraft", summary.flight_matchups.toLocaleString(),
        summary.matched_flights + " of " + summary.flights + (summary.flights == 1 ? " flight" : " flights") + " matched"),
      statTile("Flight paths matched", formatOptional(summary.flight_share, formatShare),
        "within " + formatDuration(result.max_time_difference))
    );
  }
  if (summary.site_interval_histogram) {
    $("<div>").addClass("summary-charts").appendTo(root).append(
      histogramChart(summary.site_interval_histogram, "Time between matchups",
        "Mean time from one matchup of a site to its next", "Time between matchups", { of: "sites" })
    );
  }
  const addTable = function(title, header, rows) {
    root.append($("<div>").addClass("summary-section-title").text(title));
    appendTable(root, header, rows);
  };
  if (summary.groups.length > 0) {
    addTable("Networks and other sites", ["Network", "Stations", "Matched", "Matchups", "Per station per day", "Mean time between"],
      _.map(summary.groups, function(group) {
        return [
          group.name, group.platforms.toLocaleString(), percentOf(group.matched, group.platforms), group.matchups.toLocaleString(),
          group.platforms ? formatValue(group.per_day) : "–", formatOptional(group.interval, formatDuration)
        ];
      }));
  }
  const flights = flightMatchups(result);
  if (result.flights.length > 0) {
    addTable("Flights", ["Flight", "Start (UTC)", "End (UTC)", "Length", "Matched", "Matchups", "Sites passed", "In radar coverage"],
      _.map(result.flights, function(flight) {
        return [
          flight.name, shortTime(flight.start), shortTime(flight.end), formatKilometers(flight.length),
          formatShare(flight.matched_length / flight.length), flight.matchups.length.toLocaleString(),
          flight.sites.length.toLocaleString(), formatShare(flight.radar_length / flight.length)
        ];
      }));
  }
  if (flights.length > 0) {
    addTable("Matchups with aircraft", ["Flight", "Satellite", "Instrument", "Satellite (UTC)", "Aircraft (UTC)", "Closest in time", "Path in common", "Elevation"],
      _.map(flights, function(matchup) {
        return [
          matchup.flight, matchup.satellite, matchup.instrument, shortTime(matchup.start),
          shortTime(matchup.flight_start) + " to " + matchup.flight_end.substring(11, 16),
          matchup.time_difference > 0 ? formatDuration(matchup.time_difference) : "at once",
          formatKilometers(matchup.length), formatValue(matchup.elevation) + "°"
        ];
      }));
  }
  addTable("Matchups of each satellite", ["Satellite"].concat(
    summary.sites ? ["Sites", "Matchups with sites"] : [],
    summary.radars ? ["Radars", "Matchups with radars"] : [],
    summary.flights ? ["Matchups with aircraft"] : []
  ), _.map(summary.satellites, function(s) {
    return _.map([s.satellite].concat(
      summary.sites ? [s.sites, s.site_matchups] : [],
      summary.radars ? [s.radars, s.radar_matchups] : [],
      summary.flights ? [s.flight_matchups] : []
    ), function(value) { return value.toLocaleString(); });
  }));
  if (summary.member_value) {
    renderMemberValue(root, summary.member_value, matchupValueMetrics(summary.member_value), MATCHUP_VALUE_NOTE);
  }
  root.append($("<p>").addClass("small text-muted mb-0").text(
    "A matchup is a pass of a satellite whose instruments can view a place that another platform measures. Stations and radars " +
    "are taken to measure at all times. Clouds, the reporting times of stations, and terrain that blocks radars are not considered."
  ));
}

// Jumps the animation to a time (seconds since the start of the results).
function jumpTo(result, seconds) {
  const time = Cesium.JulianDate.addSeconds(Cesium.JulianDate.fromIso8601(result.timeline.epoch), seconds, new Cesium.JulianDate());
  if (Cesium.JulianDate.greaterThan(time, viewer.clock.stopTime)) {
    return;
  }
  viewer.clock.currentTime = time;
  viewer.clock.shouldAnimate = true;
  $("#results-dialog").modal("hide");
}

function matchupExtras(result) {
  const timeline = result.timeline;
  const epoch = new Date(timeline.epoch).getTime();
  const iso = function(seconds) { return new Date(epoch + seconds * 1000).toISOString(); };
  const properties = _.map(result.points.features, "properties");
  const flights = flightMatchups(result);
  return (properties.length ? [{
    label: "Matchups CSV",
    filename: "matchups.csv",
    columns: ["satellite", "instrument", "kind", "network", "station", "name", "start", "end", "duration_s", "elevation_deg", "coverage_share"],
    rows: _.map(timeline.start, function(start, k) {
      const p = properties[timeline.target[k]];
      return [
        timeline.members[timeline.member[k]], timeline.instruments[timeline.instrument[k]], p.kind, p.group, p.station, p.name,
        iso(start), iso(timeline.end[k]), timeline.end[k] - start, timeline.elevation[k], timeline.share[k]
      ];
    })
  }] : []).concat(flights.length ? [{
    label: "Aircraft matchups CSV",
    filename: "aircraft-matchups.csv",
    columns: ["flight", "satellite", "instrument", "satellite_start", "satellite_end", "flight_start", "flight_end", "time_difference_s", "length_m", "elevation_deg"],
    rows: _.map(flights, function(m) {
      return [m.flight, m.satellite, m.instrument, m.start, m.end, m.flight_start, m.flight_end, m.time_difference, m.length, m.elevation];
    })
  }] : []);
}

// Shows the matchups of each site, radar, and flight.
function showMatchupData(analysis, onCompare) {
  const result = analysis.result;
  const epoch = new Date(result.timeline.epoch).getTime();
  const shares = _.mapValues(_.keyBy(result.cells.features, function(cell) {
    return result.cell_targets[cell.properties.cell_id][0];
  }), "properties.share");
  const seconds = function(iso) { return (new Date(iso).getTime() - epoch) / 1000; };
  const rows = _.map(result.points.features, function(feature, i) {
    const p = feature.properties;
    return {
      name: p.name,
      station: p.station,
      kind: KINDS[p.kind],
      network: p.group,
      latitude_deg: feature.geometry.coordinates[1],
      longitude_deg: feature.geometry.coordinates[0],
      matchups: p.matchups,
      satellites: p.satellites,
      first: p.first,
      interval_h: _.isNumber(p.interval) ? p.interval / 3600 : null,
      coverage_percent: _.isNumber(shares[i]) ? shares[i] * 100 : null
    };
  }).concat(_.map(result.flights, function(flight) {
    return {
      name: flight.name,
      kind: KINDS.flight,
      matchups: flight.matchups.length,
      satellites: _.uniq(_.map(flight.matchups, "satellite")).length,
      first: flight.matchups.length ? seconds(flight.matchups[0].start) : null
    };
  }));
  _.forEach(rows, function(row) {
    row.first_utc = _.isNumber(row.first) ? new Date(epoch + row.first * 1000).toISOString().substring(0, 19) + "Z" : null;
  });
  showResultsTable({
    title: "Matchups",
    columns: [
      { title: "Name", key: "name" },
      { title: "Station", key: "station" },
      { title: "Kind", key: "kind" },
      { title: "Network", key: "network" },
      { title: "Latitude (°)", key: "latitude_deg", format: fixed2 },
      { title: "Longitude (°)", key: "longitude_deg", format: fixed2 },
      { title: "Matchups", key: "matchups" },
      { title: "Satellites", key: "satellites" },
      { title: "First (UTC)", key: "first_utc" },
      { title: "Mean time between (h)", key: "interval_h", format: fixed2 }
    ].concat(result.summary.radars ? [
      { title: "Coverage observed (%)", key: "coverage_percent", format: function(value) { return Number(value).toFixed(0); } }
    ] : []),
    rows: rows,
    filename: "matchup-platforms",
    note: "Click a row to jump to its first matchup.",
    summary: function(container) { renderMatchupSummary(container, result); },
    onCompare: onCompare,
    extras: matchupExtras(result).concat(memberValueExtras(result.summary, "matchups", matchupValueMetrics)),
    onRowClick: function(row) {
      if (_.isNumber(row.first)) {
        jumpTo(result, row.first);
      }
    }
  });
}

// Sets up this module once the page has loaded (see main.js).
function setupMatchups() {
  $("#matchups-networks").on("change", "input", function() {
    checkedNetworks = $("#matchups-networks input:checked").map(function() { return $(this).val(); }).get();
    // (checking a network again takes all of its stations)
    networkMembers = _.pick(networkMembers, checkedNetworks);
    refreshAnalysisInputs();
  });
  $("#matchups-region-enabled, #matchups-targets-enabled").change(function() {
    refreshAnalysisInputs();
    renderSiteEntities();
  });
  $("#aircraft-add").click(function() {
    addPlatform(createAircraft(uniqueName("Aircraft", platformNames())));
  });
  $("#radar-add").click(function() {
    addPlatform(createRadar(uniqueName("Radar", platformNames())));
  });
  $("#platform-edit").click(openPlatformDialog);
  $("#platform-delete").click(function() {
    selectedPlatform = removeSelected(design.platforms, selectedPlatform);
    renderPlatforms();
    saveDesign();
  });
  $("#platform-dialog").on("hidden.bs.modal", function() {
    const platform = design.platforms[selectedPlatform];
    if (platform) {
      platform.name = uniqueName(platform.name, _.map(_.without(design.platforms, platform), "name"), "Platform");
    }
    renderPlatforms();
    saveDesign();
  });
  // an imported design replaces the aircraft and radars
  onDesignChange(renderPlatforms);
  // the catalog may have been asked for before signing in
  onSignedIn(function() {
    if (getAnalysisType() == "matchups") {
      loadNetworks();
    }
  });
}

// --- Analysis type ---

export const MATCHUPS = {
  label: "Surface, Radar, and Air Matchups",
  description: "When the checked satellites observe the same places as surface stations, weather radars, and aircraft, " +
    "to validate or complement their data. Animates matchups accumulating, or shows final statistics.",
  region: matchesRegion,
  grid: false,
  endpoint: "/analyze/matchups",
  readInputs: function(base) {
    return _.assign(readMatchups(base), { member_value: readMemberValue() });
  },
  writeInputs: function(request) {
    writeMatchups(request);
    writeMemberValue(request.member_value);
  },
  showData: showMatchupData,
  displayModes: [
    {
      value: "matchups", label: "Matchups so far (animated)", unit: "",
      range: rangeFromZero("matchups"),
      pointValue: function(i, t, layer) { return layer.countStarted(i, t); }
    },
    {
      value: "since", label: "Time since last matchup (animated)", unit: "h",
      reverse: true,
      range: function(features, analysis) {
        const intervals = finiteValues(features, "interval", 1 / 3600);
        return [0, intervals.length ? Math.max(1, _.max(intervals)) : analysis.duration / 3600];
      },
      pointValue: function(i, t, layer) { return layer.timeSince(i, t) / 3600; }
    },
    {
      value: "interval", label: "Mean time between matchups (final)", unit: "h",
      reverse: true, property: "interval", scale: 1 / 3600,
      range: rangeOfValues("interval", 1 / 3600)
    },
    {
      value: "final-matchups", label: "Number of matchups (final)", unit: "",
      property: "matchups",
      range: rangeFromZero("matchups")
    }
  ],
  runMetrics: {
    rows: [
      { label: "Sites matched", optional: true, value: function(s) { return s.sites ? s.matched_sites / s.sites : null; }, kind: "share" },
      { label: "Matchups of each site in a day", optional: true, value: function(s) { return s.site_matchups_per_day; }, kind: "number" },
      { label: "Mean time between matchups of a site", optional: true, value: function(s) { return s.site_interval && s.site_interval.mean; }, kind: "duration" },
      { label: "Sites", optional: true, value: function(s) { return s.sites || null; }, kind: "count" },
      { label: "Radars matched", optional: true, value: function(s) { return s.radars ? s.matched_radars / s.radars : null; }, kind: "share" },
      { label: "Matchups of each radar in a day", optional: true, value: function(s) { return s.radar_matchups_per_day; }, kind: "number" },
      { label: "Radar coverage observed in a matchup", optional: true, value: function(s) { return s.radar_share; }, kind: "share" },
      { label: "Radars", optional: true, value: function(s) { return s.radars || null; }, kind: "count" },
      { label: "Matchups with aircraft", optional: true, value: function(s) { return s.flights ? s.flight_matchups : null; }, kind: "count" },
      { label: "Flight paths matched", optional: true, value: function(s) { return s.flight_share; }, kind: "share" },
      { label: "Satellites", value: function(s) { return s.satellites.length; }, kind: "count" },
      { label: "Analysis period", value: function(s) { return s.duration; }, kind: "duration" }
    ]
  },
  // the target points are sites, with a name
  targets: "sites",
  mapSites: function() {
    return { targets: matchesTargets(), platforms: true };
  },
  updatePanels: updateMatchupPanels,
  setup: setupMatchups
};
