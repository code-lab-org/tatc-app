// Ground station catalog: adds the stations of the ground networks of the
// TAT-C system catalog to the design, for data latency analyses.

import { appendNotes, showStatus } from "./catalog.js";
import { formatError } from "./index.js";
import { addStations } from "./sites.js";

let networks = null;

function getNetwork() {
  return _.find(networks, { id: $("#station-catalog-networks").val() });
}

function getGroup(network) {
  return _.find(network.groups, { id: $("#station-catalog-groups").val() });
}

function loadNetworks() {
  $("#station-catalog-status").empty();
  if (networks) {
    return;
  }
  showStatus($("#station-catalog-status"), "Loading the catalog…");
  $.getJSON("/catalog/networks").done(function(result) {
    networks = result;
    $("#station-catalog-networks").empty().append(_.map(networks, function(network) {
      return $("<option>").val(network.id).text(network.name);
    })).val(networks[0].id);
    $("#station-catalog-status").empty();
    renderNetwork();
  }).fail(function(xhr) {
    showStatus($("#station-catalog-status"), formatError(xhr), "text-danger");
  });
}

function renderNetwork() {
  const network = getNetwork();
  $("#station-catalog-details").empty().append(
    $("<div>").text(network.operator + " · as of " + network.as_of),
    $("<div>").text(network.selection),
    $("<details>").append($("<summary>").text("Limitations"), _.map(network.limitations, function(limitation) {
      return $("<div>").addClass("mt-1").text(limitation);
    }))
  );
  $("#station-catalog-groups").empty().append(_.map(network.groups, function(group) {
    return $("<option>").val(group.id).text(group.name + " (" + countStations(group.stations.length) + ")");
  })).val(network.default_group);
  renderGroup();
}

// Lists the stations of the selected group (all checked).
function renderGroup() {
  const network = getNetwork();
  const group = getGroup(network);
  $("#station-catalog-group").text(group.description);
  $("#station-catalog-elevation").val(group.min_elevation_angle);
  $("#station-catalog-stations").empty().append(_.map(network.stations, function(station, i) {
    if (!_.includes(group.stations, station.id)) {
      return null;
    }
    const id = "station-catalog-station-" + i;
    return $("<div>").addClass("form-check").append(
      $("<input type='checkbox'>").addClass("form-check-input").attr("id", id).val(station.id).prop("checked", true),
      $("<label>").addClass("form-check-label").attr("for", id).text(station.name).append(
        $("<span>").addClass("text-muted").text(
          " (" + station.latitude.toFixed(2) + "°, " + station.longitude.toFixed(2) + "°)" +
          (station.bands.length ? " " + station.bands.join(", ") + "-band" : "")
        )
      )
    );
  }));
  updateChecked();
}

function getCheckedIds() {
  return $("#station-catalog-stations input:checked").map(function() { return $(this).val(); }).get();
}

function updateChecked() {
  const checked = getCheckedIds().length;
  $("#station-catalog-add").prop("disabled", checked == 0);
  $("#station-catalog-all").text(checked ? "Uncheck all" : "Check all");
}

function countStations(count) {
  return count + (count == 1 ? " station" : " stations");
}

function addCheckedStations() {
  const network = getNetwork();
  const status = $("#station-catalog-status");
  const text = String($("#station-catalog-elevation").val()).trim();
  const elevation = Number(text);
  if (text === "" || !(elevation >= 0 && elevation <= 90)) {
    showStatus(status, "The minimum elevation must be from 0 to 90 degrees.", "text-danger");
    return;
  }
  const ids = getCheckedIds();
  const stations = _.map(_.filter(network.stations, function(station) {
    return _.includes(ids, station.id);
  }), function(station) {
    return _.assign(_.pick(station, ["name", "latitude", "longitude", "elevation"]), station.communications ? {
      // (its antennas and receivers, for analyses of data volumes)
      communications: station.communications
    } : {}, {
      min_elevation_angle: elevation,
      min_access_time: 0
    });
  });
  const replace = $("#station-catalog-replace").is(":checked");
  const added = addStations(stations, replace);
  showStatus(status, (replace ? "Replaced the design's stations with " : "Added ") + countStations(added) +
    " of " + network.name + ".", "text-success");
  if (added < stations.length) {
    appendNotes(status, [countStations(stations.length - added) + " already in the design."]);
  }
}

// Sets up this module once the page has loaded (see main.js).
export function setupStationCatalog() {
  $("#station-catalog-dialog").on("show.bs.modal", function() {
    // (replacing stations is chosen each time)
    $("#station-catalog-replace").prop("checked", false);
    loadNetworks();
  });
  $("#station-catalog-networks").on("change", function() {
    $("#station-catalog-status").empty();
    renderNetwork();
  });
  $("#station-catalog-groups").on("change", renderGroup);
  $("#station-catalog-stations").on("change", "input", updateChecked);
  $("#station-catalog-all").click(function() {
    $("#station-catalog-stations input").prop("checked", getCheckedIds().length == 0);
    updateChecked();
  });
  $("#station-catalog-add").click(addCheckedStations);
}
