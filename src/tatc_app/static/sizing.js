// Spacecraft sizing: a first check that the spacecraft of the design are
// feasible (their propellant, mass, power, and orbit lifetimes), from what is
// known of each (the Spacecraft tab of its dialog) and assumptions common to
// all, which are part of the design.

import { design, editSatellite, onDesignChange, saveDesign } from "./design-state.js";
import { downloadFile, formatError, formatNumber, formatShare, formatValue, latestRequests, postJson, toCsv } from "./index.js";
import { missingPowerSystemFields, renderFields, SIZING_DEFAULT_FIELDS, SIZING_FIELDS } from "./schemas.js";

// The latest results, a list with that of each satellite or constellation.
let results = null;
const requests = latestRequests();

// The longest orbit lifetime computed (see `sizing/schemas.py` of the server).
const LIFETIME_LIMIT = 200;

const VIOLATIONS = {
  decay: function(size) {
    return "Its orbit decays before the end of its life.";
  },
  disposal: function(size) {
    return "It stays in orbit too long after its life: lower its orbit, or add propulsion.";
  },
  power: function(size, excess) {
    return "Its instruments and thrusters use " + formatShare(excess) + " more than its power.";
  },
  mass: function(size, excess) {
    return "Its dry mass exceeds its launch mass by " + formatShare(excess) + ".";
  },
  propellant: function(size, shortfall) {
    return "Its launch mass has room for only " + formatShare(1 - shortfall) + " of its propellant.";
  }
};

function formatYears(years) {
  if (years === null) {
    return "over " + LIFETIME_LIMIT + " years";
  }
  return years < 1 ? formatValue(365.25 * years) + " days" : formatValue(years) + " years";
}

// Appends a table of rows of cells, each a text or an element.
function appendTable(container, title, note, header, rows) {
  container.append($("<div>").addClass("summary-section-title").text(title));
  if (note) {
    container.append($("<div>").addClass("summary-section-note").text(note));
  }
  $("<div>").addClass("table-responsive").appendTo(container).append(
    $("<table>").addClass("table table-sm small mb-0").append(
      $("<thead>").append($("<tr>").append(_.map(header, function(text) { return $("<th>").text(text); }))),
      $("<tbody>").append(_.map(rows, function(row) {
        return $("<tr>").append(_.map(row, function(cell) {
          return cell instanceof $ ? $("<td>").append(cell) : $("<td>").text(cell);
        }));
      }))
    )
  );
}

function editButton(item) {
  return $("<button type='button'>").addClass("btn btn-link btn-sm p-0 text-left").text(item.system.name)
    .attr("title", "Edit what is known of the spacecraft")
    .click(function() { editSatellite(item, "#satellite-spacecraft-tab"); });
}

// Describes whether a spacecraft is feasible, or why it has no size.
function renderOutcome(result) {
  if (result.missing.length) {
    return $("<span>").addClass("text-warning").text("Missing: " + result.missing.join(", ") + ".");
  }
  if (!result.size) {
    return $("<span>").addClass("text-danger").text(result.problem);
  }
  if (_.isEmpty(result.size.violations)) {
    return $("<span>").addClass("text-success").text("Feasible");
  }
  return $("<span>").addClass("text-danger").append(_.map(result.size.violations, function(excess, name) {
    return $("<div>").text(VIOLATIONS[name] ? VIOLATIONS[name](result.size, excess) : name);
  }));
}

function renderResults() {
  const container = $("#sizing-results").empty();
  $("#sizing-csv").prop("disabled", !_.some(results, "size"));
  if (!results) {
    return;
  }
  // (the satellites as they were sized, in the same order)
  const rows = _.map(results, function(result, i) {
    return { item: design.satellites[i], result: result, size: result.size };
  });
  const sized = _.filter(rows, "size");
  appendTable(
    container, "Spacecraft",
    "Of each satellite of a constellation. The orbit lifetime is without propulsion, at the dry mass, from the start of its life: " +
    "it depends most on solar activity, so it is also given as if activity stayed low or high.",
    ["Name", "Satellites", "Altitude (km)", "Dry mass (kg)", "Propellant (kg)", "Launch mass (kg)", "Orbit lifetime", "At low / high activity", "Result"],
    _.map(rows, function(row) {
      const size = row.size;
      return [
        editButton(row.item), formatNumber(row.result.members, 0), formatNumber(row.result.altitude / 1000, 0),
        size ? formatValue(size.dry_mass) : "–",
        size ? (size.budget ? formatValue(size.propellant_mass) : "none") : "–",
        size ? formatValue(size.launch_mass) : "–",
        size ? formatYears(size.lifetime.expected) : "–",
        size ? formatYears(size.lifetime.low_activity) + " / " + formatYears(size.lifetime.high_activity) : "–",
        renderOutcome(row.result)
      ];
    })
  );
  if (sized.length) {
    const total = _.sumBy(sized, function(row) { return row.result.members * row.size.launch_mass; });
    const left = rows.length - sized.length;
    container.append($("<p>").addClass("small mt-2 mb-0").text(
      "Launch mass of all satellites: " + formatNumber(total, total < 100 ? 1 : 0) + " kg" +
      (left ? " (without the " + left + " not sized)." : ".")
    ));
  }
  const propelled = _.filter(sized, "size.budget");
  if (propelled.length) {
    appendTable(
      container, "Velocity budget (m/s)", null,
      ["Name", "Raise orbit", "Hold against drag", "Leave orbit", "Other", "Margin", "Total"],
      _.map(propelled, function(row) {
        const budget = row.size.budget;
        return [row.result.name].concat(_.map(
          [budget.raising, budget.drag, budget.disposal, budget.other, budget.margin, budget.total], formatValue
        ));
      })
    );
  }
  const powered = _.filter(sized, "size.power_system");
  if (powered.length) {
    appendTable(
      container, "Power",
      "Sized for the longest eclipse of the design life, and the sun angle at which the arrays need the most area, with arrays that track the sun.",
      ["Name", "Instruments (W)", "Spacecraft (W)", "Array area (m²)", "Array mass (kg)", "Battery (Wh)", "Battery mass (kg)", "Longest eclipse"],
      _.map(powered, function(row) {
        const system = row.size.power_system;
        return [
          row.result.name, formatValue(row.size.payload_power), formatValue(row.size.power),
          formatValue(system.array_area), formatValue(system.array_mass),
          formatValue(system.battery_capacity), formatValue(system.battery_mass),
          formatShare(system.eclipse_fraction) + " of the orbit"
        ];
      })
    );
  }
}

function showError(message) {
  $("#sizing-error").text(message || "").toggle(Boolean(message));
}

function isOpen() {
  return $("#sizing-dialog").hasClass("show");
}

// Sizes the spacecraft of the design with the server.
function updateSizing() {
  const isLatest = requests.start();
  // (the former results show until the new ones, but are out of date)
  results = null;
  $("#sizing-csv").prop("disabled", true);
  showError();
  const missing = missingPowerSystemFields(design.sizing);
  if (design.satellites.length == 0 || missing.length) {
    renderResults();
    showError(missing.length
      ? "To size solar arrays and batteries, enter: " + missing.join(", ").toLowerCase() + "."
      : "The design has no satellites.");
    return;
  }
  postJson("/size/spacecraft", {
    satellites: _.map(design.satellites, "system"),
    assumptions: design.sizing.assumptions || {},
    start: design.sizing.start || null
  }).done(function(response) {
    if (isLatest()) {
      results = response;
      renderResults();
    }
  }).fail(function(xhr) {
    if (isLatest()) {
      renderResults();
      showError(formatError(xhr));
    }
  });
}

function renderForm() {
  function changed(key) {
    saveDesign();
    if (key == "assumptions.power_system") {
      // (its fields show only if it is sized)
      renderForm();
    }
    updateSizing();
  }
  renderFields($("#sizing-fields"), SIZING_FIELDS, design.sizing, changed, 4);
  renderFields($("#sizing-default-fields"), SIZING_DEFAULT_FIELDS, design.sizing, changed, 4);
}

function downloadResults() {
  const columns = [
    "name", "satellites", "altitude", "dry_mass", "propellant_mass", "launch_mass", "design_life", "ballistic_coefficient",
    "lifetime", "lifetime_low_activity", "lifetime_high_activity", "delta_v_raising", "delta_v_drag", "delta_v_disposal",
    "delta_v_other", "delta_v_margin", "delta_v_total", "payload_power", "power", "array_area", "array_mass",
    "battery_capacity", "battery_mass", "violations", "missing", "problem"
  ];
  downloadFile("tatc-sizing.csv", toCsv(columns, _.map(results, function(result) {
    const size = result.size || {};
    const values = _.assign(
      { satellites: result.members, violations: _.keys(size.violations).join(" ") },
      _.omit(size, ["lifetime", "violations"]),
      _.pick(size.power_system, ["array_area", "array_mass", "battery_capacity", "battery_mass"]),
      _.mapKeys(size.budget, function(value, key) { return "delta_v_" + key; }),
      size.lifetime ? {
        lifetime: size.lifetime.expected,
        lifetime_low_activity: size.lifetime.low_activity,
        lifetime_high_activity: size.lifetime.high_activity
      } : {},
      { name: result.name, altitude: result.altitude, missing: result.missing.join(", "), problem: result.problem }
    );
    return _.map(columns, function(column) { return values[column]; });
  })), "text/csv");
}

// Sets up this module once the page has loaded (see main.js).
export function setupSizing() {
  $("#sizing-dialog").on("show.bs.modal", function() {
    renderForm();
    updateSizing();
  }).on("hidden.bs.modal", requests.cancel);
  // satellites edited from the dialog are sized again
  onDesignChange(function() {
    if (isOpen()) {
      updateSizing();
    }
  });
  // (closing a dialog over another stops the other from scrolling)
  $("#satellite-dialog").on("hidden.bs.modal", function() {
    if (isOpen()) {
      $("body").addClass("modal-open");
    }
  });
  $("#sizing-csv").click(downloadResults);
}
