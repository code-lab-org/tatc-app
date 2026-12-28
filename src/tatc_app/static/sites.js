// Sites of analyses: the ground stations and relays of data latency analyses
// and the target points of point access, tasking, and matchup analyses, listed in the Analysis tab
// and shown on the map while editing them.
//
// Stations, relays, and targets are part of the design: edits save the design
// (saveDesign) without notifying design listeners, which react to changes of
// the satellites (see design-state.js).

import { optionalNumber } from "./analysis-types.js";
import { analysisResult, getAnalysisType } from "./analysis.js";
import { design, onDesignChange, saveDesign } from "./design-state.js";
import { formatError, isMapPicking, removeSelected, renderSelectableList, startMapPick, stopMapPick, uniqueName } from "./index.js";
import { matchesTargets } from "./matchups.js";
import { createRelay, createStation, relayLongitudes, RELAY_FIELDS, renameRelay, renderFields, STATION_FIELDS } from "./schemas.js";
import { tasksGrid, tasksThroughStations } from "./tasking.js";
import { viewer } from "./viewer.js";

// data source of the sites shown on the map
export let siteSource = null;

// --- Ground stations ---

let selectedStation = -1;

export function renderStations() {
  renderSelectableList($("#stations"), design.stations, selectedStation, {
    buttons: "#station-edit, #station-delete",
    renderItem: function(station) {
      return [
        $("<i>").addClass("fas fa-broadcast-tower mr-2"),
        $("<span>").text(station.name),
        $("<span>").addClass("ml-2 text-muted").text(
          "(" + Number(station.latitude).toFixed(2) + "°, " + Number(station.longitude).toFixed(2) + "°)"
        )
      ];
    },
    onSelect: function(i) {
      selectedStation = i;
      renderStations();
    },
    onOpen: function(i) {
      selectedStation = i;
      openStationDialog();
    }
  });
  renderSiteEntities();
}

function openStationDialog() {
  const station = design.stations[selectedStation];
  if (!station) {
    return;
  }
  renderFields($("#station-fields"), STATION_FIELDS, station, function() {
    renderStations();
    saveDesign();
  });
  $("#station-dialog").modal("show");
}

// Adds stations to the design (or replaces its stations with them), renaming
// those whose names are taken, and leaving out those it already has (with
// the same name and position). Returns the number added.
export function addStations(stations, replace) {
  if (replace) {
    design.stations.splice(0);
  }
  const added = _.differenceWith(stations, design.stations, function(a, b) {
    return a.name == b.name && Number(a.latitude) == Number(b.latitude) && Number(a.longitude) == Number(b.longitude);
  });
  _.forEach(added, function(station) {
    design.stations.push(_.assign({}, station, {
      name: uniqueName(station.name, _.map(design.stations, "name"), "Station")
    }));
  });
  selectedStation = -1;
  renderStations();
  saveDesign();
  return added.length;
}

// --- Relays ---

// altitude (meters) of geostationary satellites
const GEOSTATIONARY_ALTITUDE = 35786e3;

let selectedRelay = -1;

function renderRelays() {
  renderSelectableList($("#relays"), design.relays, selectedRelay, {
    buttons: "#relay-edit, #relay-delete",
    renderItem: function(relay) {
      const count = relay.satellites.length;
      return [
        $("<i>").addClass("fas fa-satellite-dish mr-2"),
        $("<span>").text(relay.name),
        $("<span>").addClass("ml-2 text-muted").text("(" + count + (count == 1 ? " satellite)" : " satellites)"))
      ];
    },
    onSelect: function(i) {
      selectedRelay = i;
      renderRelays();
    },
    onOpen: function(i) {
      selectedRelay = i;
      openRelayDialog();
    }
  });
  $("#relay-note").toggle(design.relays.length > 0);
  renderSiteEntities();
}

function openRelayDialog() {
  const relay = design.relays[selectedRelay];
  if (!relay) {
    return;
  }
  renderFields($("#relay-fields"), RELAY_FIELDS, relay, function() {
    // (its satellites are named after it)
    renameRelay(relay, relay.name);
    renderRelays();
    saveDesign();
  });
  $("#relay-dialog").modal("show");
}

function addRelay(relay) {
  design.relays.push(relay);
  selectedRelay = design.relays.length - 1;
  renderRelays();
  saveDesign();
}

// Adds the relays of the TAT-C system catalog (NASA's TDRS) that the design
// does not have, with the settings of a new relay.
function addCatalogRelays() {
  const status = $("#relay-status").removeClass("text-danger").text("Loading the catalog…").show();
  $.getJSON("/catalog/relays").done(function(entries) {
    const names = _.map(_.flatMap(design.relays, "satellites"), "name");
    const messages = _.map(entries, function(entry) {
      const satellites = _.map(entry.relay.satellites, function(satellite) {
        return _.pick(satellite, ["type", "name", "orbit"]);
      });
      if (_.intersection(names, _.map(satellites, "name")).length) {
        return entry.relay.name + " is already in the design.";
      }
      const name = uniqueName(entry.relay.name, _.map(design.relays, "name"));
      addRelay(_.assign(createRelay(name), { satellites: satellites },
        entry.relay.communications ? { communications: entry.relay.communications } : {}));
      return "Added " + _.map(satellites, "name").join(", ") + ".";
    });
    status.text(messages.join(" "));
  }).fail(function(xhr) {
    status.addClass("text-danger").text(formatError(xhr));
  });
}

// --- Target points ---

let selectedTarget = -1;
// the target of the dialog (or none, to add one)
let editedTarget = null;

// The name of a target (by its index, if it has none).
export function targetName(target, i) {
  return target.name || "Point " + i;
}

// Describes the priority and window of the request of a target, if any.
function describeRequest(target) {
  const parts = _.isNumber(target.priority) && target.priority != 1 ? ["priority " + target.priority] : [];
  if (_.isNumber(target.onset) || _.isNumber(target.expires)) {
    parts.push((_.isNumber(target.onset) ? "from " + target.onset + " h " : "") +
      (_.isNumber(target.expires) ? "until " + target.expires + " h" : ""));
  }
  return parts.length ? " " + parts.join(", ") : "";
}

function renderTargets() {
  renderSelectableList($("#targets"), design.targets, selectedTarget, {
    buttons: "#target-edit, #target-delete",
    renderItem: function(target, i) {
      return [
        $("<i>").addClass("fas fa-map-marker-alt mr-2"),
        $("<span>").text(targetName(target, i) + " (" + Number(target.latitude).toFixed(3) + "°, " + Number(target.longitude).toFixed(3) + "°)"),
        $("<span>").addClass("text-muted").text(getAnalysisType() == "tasking" ? describeRequest(target) : "")
      ];
    },
    onSelect: function(i) {
      selectedTarget = i;
      renderTargets();
    },
    onOpen: function(i) {
      selectedTarget = i;
      openTargetDialog(design.targets[i]);
    }
  });
  renderSiteEntities();
}

// The inputs of the target dialog: of tasking requests, but for the position.
const TARGET_INPUTS = ["name", "priority", "onset", "expires"];

// Opens the dialog to edit a target, or add one.
function openTargetDialog(target) {
  editedTarget = target || null;
  $("#target-dialog-title").text(target ? "Edit Target Point" : "Add Target Point");
  $("#target-ok").text(target ? "Save" : "Add");
  $("#target-error").hide();
  $(".target-request").toggle(getAnalysisType() == "tasking");
  // (matchups name their sites)
  $(".target-named").toggle(_.includes(["tasking", "matchups"], getAnalysisType()));
  if (target) {
    $("#target-latitude").val(target.latitude);
    $("#target-longitude").val(target.longitude);
  }
  _.forEach(TARGET_INPUTS, function(key) {
    const value = target && target[key];
    $("#target-" + key).val(_.isNil(value) ? "" : value);
  });
  $("#target-dialog").modal("show");
}

// Tests a target, returning what is wrong with it (or null).
function checkTarget(target) {
  const within = function(value, limit) { return _.isFinite(value) && Math.abs(value) <= limit; };
  if (!within(target.latitude, 90)) {
    return "The latitude must be from -90 to 90.";
  }
  if (!within(target.longitude, 180)) {
    return "The longitude must be from -180 to 180.";
  }
  if ("priority" in target && !(target.priority > 0)) {
    return "The priority must be positive (or blank).";
  }
  if ("onset" in target && !(target.onset >= 0)) {
    return "The start of the window must not be negative (or blank).";
  }
  if ("expires" in target && !(target.expires > (target.onset || 0))) {
    return "The window must end after it starts (or have no end).";
  }
  return null;
}

// Adds (or saves) the target of the dialog, or shows what is wrong with it.
function saveTarget() {
  const target = { latitude: optionalNumber("#target-latitude"), longitude: optionalNumber("#target-longitude") };
  _.forEach(TARGET_INPUTS, function(key) {
    const value = key == "name" ? _.trim($("#target-name").val()) : optionalNumber("#target-" + key);
    if (value !== null && value !== "") {
      target[key] = value;
    }
  });
  const error = checkTarget(target);
  if (error) {
    $("#target-error").text(error).show();
    return;
  }
  if (editedTarget) {
    design.targets[design.targets.indexOf(editedTarget)] = target;
  } else {
    design.targets.push(target);
    selectedTarget = design.targets.length - 1;
  }
  renderTargets();
  saveDesign();
  $("#target-dialog").modal("hide");
}

// Parses a list of targets, one a line: latitude, longitude, and optionally a
// priority and a name. Throws an error for a line that is not valid.
export function parseTargets(text) {
  const lines = _.map(text.split(/\r?\n/), _.trim);
  return _.compact(_.map(lines, function(line, i) {
    if (!line) {
      return null;
    }
    const parts = _.map(line.split(/[,;\t]/), _.trim);
    const number = function(part) { return part ? Number(part) : NaN; };
    const target = { latitude: number(parts[0]), longitude: number(parts[1]) };
    if (parts[2]) {
      target.priority = Number(parts[2]);
    }
    const name = parts.slice(3).join(", ");
    if (name) {
      target.name = name;
    }
    const error = checkTarget(target);
    if (error) {
      throw new Error("Line " + (i + 1) + ": " + error);
    }
    return target;
  }));
}

// Adds the targets of the list dialog (or replaces those of the design).
function saveTargetList() {
  let targets;
  try {
    targets = parseTargets($("#target-list-text").val());
  } catch (error) {
    $("#target-list-error").text(error.message).show();
    return;
  }
  if (targets.length == 0) {
    $("#target-list-error").text("Enter at least one target.").show();
    return;
  }
  if ($("#target-list-replace").is(":checked")) {
    design.targets.splice(0);
  }
  Array.prototype.push.apply(design.targets, targets);
  selectedTarget = -1;
  renderTargets();
  saveDesign();
  $("#target-list-dialog").modal("hide");
}

export function addTarget(latitude, longitude) {
  design.targets.push({ latitude: latitude, longitude: longitude });
  selectedTarget = design.targets.length - 1;
  renderTargets();
  saveDesign();
}

function addPickedTarget(cartesian) {
  const cartographic = Cesium.Cartographic.fromCartesian(cartesian);
  addTarget(
    Number(Cesium.Math.toDegrees(cartographic.latitude).toFixed(4)),
    Number(Cesium.Math.toDegrees(cartographic.longitude).toFixed(4))
  );
}

// Shows the stations, relays, and targets being edited on the map, of those that
// the selected analysis takes.
export function renderSiteEntities() {
  if (!siteSource) {
    return;
  }
  siteSource.entities.removeAll();
  const type = getAnalysisType();
  const visible = $("#nav-analysis-tab").hasClass("active")
    && !(analysisResult && analysisResult.type == type);
  siteSource.show = visible;
  function addSite(latitude, longitude, name, point) {
    siteSource.entities.add({
      position: Cesium.Cartesian3.fromDegrees(longitude, latitude),
      point: _.assign({ outlineColor: Cesium.Color.BLACK, outlineWidth: 1, disableDepthTestDistance: 1e12 }, point),
      label: { text: name, font: "11px sans-serif", pixelOffset: new Cesium.Cartesian2(8, 0), horizontalOrigin: Cesium.HorizontalOrigin.LEFT, style: Cesium.LabelStyle.FILL_AND_OUTLINE, outlineWidth: 2, disableDepthTestDistance: 1e12 }
    });
  }
  if (type == "latency" || (type == "tasking" && tasksThroughStations())) {
    // (as in the animation of each analysis)
    const color = Cesium.Color.fromCssColorString(type == "latency" ? "#ffd166" : "#c9b8ff");
    _.forEach(design.stations, function(station) {
      addSite(station.latitude, station.longitude, station.name, { pixelSize: 9, color: color });
    });
  }
  if (type == "latency") {
    _.forEach(design.relays, function(relay) {
      _.forEach(relayLongitudes(relay), function(longitude, i) {
        siteSource.entities.add({
          position: Cesium.Cartesian3.fromDegrees(longitude, 0, GEOSTATIONARY_ALTITUDE),
          point: { pixelSize: 8, color: Cesium.Color.fromCssColorString("#c9b8ff"), outlineColor: Cesium.Color.WHITE, outlineWidth: 1 },
          label: { text: relay.satellites[i].name, font: "11px sans-serif", pixelOffset: new Cesium.Cartesian2(8, 0), horizontalOrigin: Cesium.HorizontalOrigin.LEFT, style: Cesium.LabelStyle.FILL_AND_OUTLINE, outlineWidth: 2 }
        });
      });
    });
  } else if (type == "access" || (type == "tasking" && !tasksGrid()) || (type == "matchups" && matchesTargets())) {
    _.forEach(design.targets, function(target, i) {
      addSite(target.latitude, target.longitude, targetName(target, i), { pixelSize: 8, color: Cesium.Color.WHITE });
    });
  }
  if (type == "matchups") {
    _.forEach(design.platforms, function(platform) {
      if (platform.type == "radar") {
        addSite(platform.latitude, platform.longitude, platform.name, { pixelSize: 8, color: Cesium.Color.fromCssColorString("#c9b8ff") });
        return;
      }
      // the path of an aircraft, from its takeoff
      const color = Cesium.Color.fromCssColorString("#ffd166");
      const waypoints = _.map(platform.waypoints, function(point) {
        return Cesium.Cartesian3.fromDegrees(point.longitude, point.latitude);
      });
      if (waypoints.length > 0) {
        addSite(platform.waypoints[0].latitude, platform.waypoints[0].longitude, platform.name, { pixelSize: 8, color: color });
        siteSource.entities.add({ polyline: { positions: waypoints, width: 2, material: color, clampToGround: true } });
      }
    });
  }
}

// Sets up this module once the page has loaded (see main.js).
export function setupSites() {
  siteSource = new Cesium.CustomDataSource("sites");
  viewer.dataSources.add(siteSource);

  // stations
  $("#station-add").click(function() {
    design.stations.push(createStation(uniqueName("Station", _.map(design.stations, "name"))));
    selectedStation = design.stations.length - 1;
    renderStations();
    openStationDialog();
  });
  $("#station-edit").click(openStationDialog);
  $("#station-delete").click(function() {
    selectedStation = removeSelected(design.stations, selectedStation);
    renderStations();
    saveDesign();
  });
  $("#station-dialog").on("hidden.bs.modal", function() {
    const station = design.stations[selectedStation];
    if (station) {
      station.name = uniqueName(station.name, _.map(_.without(design.stations, station), "name"), "Station");
    }
    renderStations();
    saveDesign();
  });

  // relays
  $("#relay-add").click(function() {
    $("#relay-status").hide();
    addRelay(createRelay(uniqueName("Relay", _.map(design.relays, "name"))));
    openRelayDialog();
  });
  $("#relay-edit").click(openRelayDialog);
  $("#relay-delete").click(function() {
    $("#relay-status").hide();
    selectedRelay = removeSelected(design.relays, selectedRelay);
    renderRelays();
    saveDesign();
  });
  $("#relay-catalog").click(addCatalogRelays);
  $("#relay-dialog").on("hidden.bs.modal", function() {
    const relay = design.relays[selectedRelay];
    if (relay) {
      renameRelay(relay, uniqueName(relay.name, _.map(_.without(design.relays, relay), "name"), "Relay"));
    }
    renderRelays();
    saveDesign();
  });

  // targets
  $("#target-pick").click(function() {
    if (isMapPicking($(this))) {
      stopMapPick();
    } else {
      startMapPick($(this), addPickedTarget);
    }
  });
  $("#target-add").click(function() { openTargetDialog(null); });
  $("#target-edit").click(function() { openTargetDialog(design.targets[selectedTarget]); });
  $("#target-ok").click(saveTarget);
  $("#target-list-open").click(function() {
    $("#target-list-error").hide();
    $("#target-list-dialog").modal("show");
  });
  $("#target-list-ok").click(saveTargetList);
  // (the list shows the requests of targets only for tasking)
  $("#analysis-type").change(renderTargets);
  $("#target-delete").click(function() {
    selectedTarget = removeSelected(design.targets, selectedTarget);
    renderTargets();
    saveDesign();
  });

  // an imported design replaces the stations, relays, and targets
  onDesignChange(function() {
    renderStations();
    renderRelays();
    renderTargets();
  });
}
