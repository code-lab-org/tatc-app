// Design sweeps: the parameters of the design to vary, and the costs, of the
// Analysis tab, and the results: a chart of the designs by two metrics, with
// those that trade off best (the Pareto front), and a table of all of them.

import { scatterChart } from "../charts.js";
import { design, notifyDesignChange, onDesignChange, validateItem } from "../design-state.js";
import { flashStatus, formatNumber, formatValue, showResultsTable } from "../index.js";
import { getPointsSpec } from "../region.js";
import { createDefault, formatFieldValues, missingPowerSystemFields, parseFieldValues, renderFields, SWEEP_COST_FIELDS, sweepParameters } from "../schemas.js";
import { statTile } from "../summary.js";
import { InputError, readEventResponse, writeEventResponse } from "./options.js";

// The parameters to vary: {system (its name), path, text (its values, as typed)}.
let parameters = [];
let costs = createDefault({ fields: SWEEP_COST_FIELDS });

const VIOLATIONS = {
  decay: "decays before the end of its life",
  disposal: "stays in orbit too long after its life",
  power: "uses more than its power",
  mass: "exceeds its launch mass",
  propellant: "has no room for its propellant"
};

// The metrics by which to compare designs: whether `less` is better, and how
// they show in the chart and the table (in a unit, by `scale`).
const METRICS = [
  { key: "cost", label: "Cost", path: "size.cost.total", less: true },
  { key: "launch_mass", label: "Launch mass", unit: "kg", path: "size.launch_mass", less: true },
  { key: "satellites", label: "Satellites", path: "satellites", less: true },
  { key: "planes", label: "Orbit planes", path: "size.planes", less: true },
  { key: "revisit", label: "Mean revisit time", unit: "h", scale: 3600, path: "metrics.revisit", less: true },
  { key: "response", label: "Mean response time", unit: "h", scale: 3600, path: "metrics.response", less: true },
  { key: "within_deadline", label: "Events within deadline", unit: "%", scale: 0.01, path: "metrics.within_deadline" },
  { key: "observed", label: "Region observed", unit: "%", scale: 0.01, path: "metrics.observed" },
  { key: "revisited", label: "Region observed twice", unit: "%", scale: 0.01, path: "metrics.revisited" }
];
// the metrics of the chart, as last chosen
let chosen = { x: null, y: null };

// --- Inputs ---

function findItem(name) {
  return _.find(design.satellites, function(item) { return item.system.name === name; });
}

function findParameter(system, path) {
  return _.find(sweepParameters(system), { path: path });
}

// A label of a parameter among the others of a sweep: with its instrument, if
// the system has several.
function parameterLabel(system, option) {
  const many = system && (system.instruments || []).length > 1;
  return (option.instrument && many ? option.instrument + ": " : "") + option.field.label;
}

function withUnit(label, unit) {
  return unit ? label + " (" + unit + ")" : label;
}

function changeCount() {
  let text = "";
  try {
    const counts = _.map(parameters, function(parameter) { return readValues(parameter).length; });
    const count = _.reduce(counts, _.multiply, 1);
    text = parameters.length ? formatNumber(count, 0) + (count == 1 ? " design" : " designs") : "";
  } catch {
    text = "";
  }
  $("#sweep-count").text(text);
}

// Reads the values of a parameter, throwing an `InputError` if not valid.
function readValues(parameter) {
  const option = findParameter(findItem(parameter.system).system, parameter.path);
  let values;
  try {
    values = parseFieldValues(option.field, parameter.text);
  } catch (e) {
    throw new InputError(option.field.label + ": " + e.message);
  }
  if (values.length == 0) {
    throw new InputError("Enter values of " + option.field.label.toLowerCase() + " separated by commas.");
  }
  if (_.uniq(values).length < values.length) {
    throw new InputError("The values of " + option.field.label.toLowerCase() + " repeat.");
  }
  return values;
}

// The current value of a parameter in the design, to start its values from.
function currentText(system, option) {
  return formatFieldValues(option.field, [_.get(system, option.path)]);
}

function renderParameters() {
  const container = $("#sweep-parameters").empty();
  const several = design.satellites.length > 1;
  _.forEach(parameters, function(parameter, i) {
    const system = findItem(parameter.system).system;
    const option = findParameter(system, parameter.path);
    const select = $("<select>").addClass("custom-select custom-select-sm").attr("aria-label", "Parameter " + (i + 1));
    _.forEach(design.satellites, function(item) {
      _.forEach(_.groupBy(sweepParameters(item.system), "group"), function(options, group) {
        $("<optgroup>").attr("label", (several ? item.system.name + " – " : "") + group).append(_.map(options, function(o) {
          return $("<option>").val(JSON.stringify([item.system.name, o.path])).text(o.field.label);
        })).appendTo(select);
      });
    });
    select.val(JSON.stringify([parameter.system, parameter.path])).on("change", function() {
      const value = JSON.parse(this.value);
      const target = findItem(value[0]).system;
      parameters[i] = { system: value[0], path: value[1], text: currentText(target, findParameter(target, value[1])) };
      renderParameters();
      $("#sweep-parameters input").eq(i).trigger("focus");
    });
    const input = $("<input type='text'>").addClass("form-control")
      .attr("aria-label", "Values of " + option.field.label)
      .attr("aria-describedby", "sweep-parameters-help")
      .attr("placeholder", option.field.type == "time" ? "such as 09:30, 10:30" : "values, or start:end:step")
      .val(parameter.text)
      .on("input", function() {
        parameter.text = this.value;
        changeCount();
      });
    container.append($("<div>").addClass("sweep-parameter form-row").append(
      $("<div>").addClass("col-5").append(select),
      $("<div>").addClass("col-7").append($("<div>").addClass("input-group input-group-sm").append(
        input,
        $("<div>").addClass("input-group-append").append(
          option.field.unit ? $("<span>").addClass("input-group-text").text(option.field.unit) : null,
          $("<button type='button'>").addClass("btn btn-secondary").attr("title", "Remove").attr("aria-label", "Remove parameter " + (i + 1))
            .append($("<i>").addClass("fas fa-minus"))
            .on("click", function() {
              parameters.splice(i, 1);
              renderParameters();
            })
        )
      ))
    ));
  });
  changeCount();
}

// Adds the first parameter not yet varied.
function addParameter() {
  _.forEach(design.satellites, function(item) {
    const option = _.find(sweepParameters(item.system), function(o) {
      return !_.some(parameters, { system: item.system.name, path: o.path });
    });
    if (option) {
      parameters.push({ system: item.system.name, path: option.path, text: currentText(item.system, option) });
      renderParameters();
      $("#sweep-parameters select").last().trigger("focus");
      return false;
    }
  });
}

// Forgets the parameters that the design no longer has.
function updateParameters() {
  parameters = _.filter(parameters, function(parameter) {
    const item = findItem(parameter.system);
    return item && findParameter(item.system, parameter.path);
  });
  renderParameters();
}

function renderCosts() {
  renderFields($("#sweep-costs"), SWEEP_COST_FIELDS, costs, _.noop);
}

// Reads the request of a sweep from the inputs of the tab: that of the shared
// inputs (`base`), the points, and the options of event response.
function readSweep(base, points, eventResponse) {
  if (parameters.length == 0) {
    throw new InputError("Add a parameter to vary.");
  }
  if (!_.isEmpty(base.excludeMembers)) {
    throw new InputError("A sweep analyzes whole constellations: check every satellite of those checked in the Display panel.");
  }
  const missing = missingPowerSystemFields(design.sizing);
  if (missing.length) {
    throw new InputError("Sizing (Design tab) needs: " + missing.join(", ").toLowerCase() + ".");
  }
  return {
    satellites: base.satellites,
    start: base.start,
    end: base.end,
    points: points,
    parameters: _.map(parameters, function(parameter) {
      const index = _.findIndex(base.satellites, { name: parameter.system });
      if (index < 0) {
        throw new InputError("Check “" + parameter.system + "” in the Display panel, or do not vary it.");
      }
      if (base.satellites[index] !== findItem(parameter.system).system) {
        throw new InputError("Check every instrument of “" + parameter.system + "” in the Display panel to vary it.");
      }
      return { system: index, path: parameter.path, values: readValues(parameter) };
    }),
    event_response: eventResponse,
    sizing: { assumptions: design.sizing.assumptions || {}, start: design.sizing.start || null },
    costs: $("#sweep-costs-enabled").is(":checked") ? _.cloneDeep(costs) : null
  };
}

// Sets the inputs of the tab from the request of a sweep.
function writeSweep(request) {
  parameters = _.compact(_.map(request.parameters, function(parameter) {
    const name = request.satellites[parameter.system || 0].name;
    const item = findItem(name);
    const option = item && findParameter(item.system, parameter.path);
    return option ? { system: name, path: parameter.path, text: formatFieldValues(option.field, parameter.values) } : null;
  }));
  renderParameters();
  $("#sweep-costs-enabled").prop("checked", Boolean(request.costs));
  $("#sweep-costs-options").toggle(Boolean(request.costs));
  if (request.costs) {
    costs = _.omitBy(_.cloneDeep(request.costs), _.isNil);
    renderCosts();
  }
}

// --- Results ---

function metricValue(metric, result) {
  const value = _.get(result, metric.path);
  return _.isNil(value) ? null : value / (metric.scale || 1);
}

function isBroken(result) {
  return !_.isEmpty(_.get(result, "size.violations"));
}

// Finds the marks ({x, y, broken}) on the Pareto front: those that break no
// constraint and that no other such mark beats, being no worse by both metrics
// and better by one.
export function findFront(marks, lessX, lessY) {
  const feasible = _.reject(marks, "broken");
  const costX = function(m) { return lessX ? m.x : -m.x; };
  const costY = function(m) { return lessY ? m.y : -m.y; };
  return _.filter(feasible, function(m) {
    return !_.some(feasible, function(other) {
      return costX(other) <= costX(m) && costY(other) <= costY(m) &&
        (costX(other) < costX(m) || costY(other) < costY(m));
    });
  });
}

// Describes the parameters of results: {label, title (with its unit), key, and
// `format(value)`}. Those of a satellite no longer in the design (or of a form it
// no longer has) show in SI units.
function describeParameters(summary) {
  const several = _.uniq(_.map(summary.parameters, "system")).length > 1;
  return _.map(summary.parameters, function(parameter, i) {
    const item = findItem(parameter.system);
    const option = item && findParameter(item.system, parameter.path);
    const label = (several ? parameter.system + ": " : "") + (option ? parameterLabel(item.system, option) : parameter.path);
    const unit = option && option.field.unit;
    return {
      key: "parameter_" + i,
      label: label,
      title: withUnit(label, unit),
      format: function(value) { return option ? formatFieldValues(option.field, [value]) : String(value); },
      unit: unit
    };
  });
}

function describeDesign(described, result) {
  return _.map(described, function(parameter, i) {
    return parameter.label + " " + parameter.format(result.values[i]) + (parameter.unit ? " " + parameter.unit : "");
  });
}

// Describes the constraints a design breaks, and what is not known of it.
function describeNotes(result) {
  if (result.problem) {
    return "Not valid: " + result.problem;
  }
  const size = result.size || {};
  return _.map(size.violations, function(names, system) {
    return system + " " + _.map(names, function(name) { return VIOLATIONS[name] || name; }).join(", ") + ".";
  }).concat(size.notes || []).join(" ");
}

// Sets the values of a design of a sweep in the design of the app.
function useDesign(summary, described, index) {
  const result = summary.designs[index];
  if (result.problem) {
    alert("Design " + (index + 1) + " is not valid: " + result.problem);
    return;
  }
  const missing = _.find(summary.parameters, function(parameter) { return !findItem(parameter.system); });
  if (missing) {
    alert("The design no longer has “" + missing.system + "”.");
    return;
  }
  const values = describeDesign(described, result).join(", ");
  if (!confirm("Change the current design to design " + (index + 1) + " (" + values + ")?")) {
    return;
  }
  const items = _.uniq(_.map(summary.parameters, function(parameter) { return findItem(parameter.system); }));
  _.forEach(items, function(item) {
    // (a copy, as the request of the results keeps the former)
    item.system = _.cloneDeep(item.system);
  });
  _.forEach(summary.parameters, function(parameter, i) {
    _.set(findItem(parameter.system).system, parameter.path, result.values[i]);
  });
  _.forEach(items, validateItem);
  notifyDesignChange();
  $("#results-dialog").modal("hide");
  flashStatus($("#run-saved"), "The design is now design " + (index + 1) + " of the sweep.");
}

// Renders the summary of a sweep: its designs by two metrics.
function renderSweepSummary(container, summary, described) {
  const root = $("<div>").addClass("summary").appendTo($(container).empty());
  const valid = _.reject(summary.designs, "problem");
  const available = _.filter(METRICS, function(metric) {
    return _.some(valid, function(result) { return metricValue(metric, result) !== null; });
  });
  const has = function(key) { return _.some(available, { key: key }); };
  // (designs without points, or that fail, have no metrics of their coverage)
  const others = _.map(available, "key");
  const x = has(chosen.x) ? chosen.x : _.find(["cost", "satellites"].concat(others), has);
  const y = has(chosen.y) ? chosen.y : _.find(["response", "revisit", "observed"].concat(_.without(others, x), x), has);
  const tiles = $("<div>").addClass("summary-tiles").appendTo(root);
  const broken = _.filter(valid, isBroken).length;
  const invalid = summary.designs.length - valid.length;
  tiles.append(statTile("Designs", formatNumber(summary.designs.length, 0), _.compact([
    broken ? formatNumber(broken, 0) + " break a constraint" : null,
    invalid ? formatNumber(invalid, 0) + " not valid" : null
  ]).join(" · ")));
  if (available.length == 0) {
    $("<p>").addClass("small text-muted").text("No design has results to compare: see the notes of each.").appendTo(root);
    return;
  }
  const frontTile = $("<div>").appendTo(tiles).css("display", "contents");
  const axes = $("<div>").addClass("sweep-axes").appendTo(root);
  const charts = $("<div>").addClass("summary-charts").appendTo(root);

  function axisSelect(id, label, value) {
    const select = $("<select>").addClass("custom-select custom-select-sm").attr("id", id).append(_.map(available, function(metric) {
      return $("<option>").val(metric.key).text(metric.label);
    })).val(value).on("change", function() {
      chosen = { x: $("#sweep-x").val(), y: $("#sweep-y").val() };
      render();
    });
    axes.append($("<label>").addClass("mb-0").attr("for", id).text(label), select);
  }
  axisSelect("sweep-x", "Compare", x);
  axisSelect("sweep-y", "with", y);

  function render() {
    const metricX = _.find(available, { key: $("#sweep-x").val() });
    const metricY = _.find(available, { key: $("#sweep-y").val() });
    const marks = _.compact(_.map(summary.designs, function(result, i) {
      const mark = { index: i, x: metricValue(metricX, result), y: metricValue(metricY, result), broken: isBroken(result) };
      if (mark.x === null || mark.y === null) {
        return null;
      }
      const show = function(metric, value) {
        return metric.label + " " + formatValue(value) + (metric.unit == "%" ? "%" : metric.unit ? " " + metric.unit : "");
      };
      mark.label = "Design " + (i + 1);
      mark.details = describeDesign(described, result).concat(_.uniq([show(metricX, mark.x), show(metricY, mark.y)]));
      return mark;
    }));
    const front = _.sortBy(findFront(marks, metricX.less, metricY.less), "x");
    _.forEach(front, function(mark) { mark.front = true; });
    frontTile.empty().append(statTile("On the front", formatNumber(front.length, 0), front.length
      ? "no other design is better by one metric and as good by the other"
      : "every design breaks a constraint"));
    charts.empty();
    if (marks.length == 0) {
      charts.append($("<p>").addClass("small text-muted").text("No design has both metrics."));
      return;
    }
    charts.append(scatterChart(
      marks,
      metricY.label + " by " + metricX.label.toLowerCase(),
      withUnit(metricY.label, metricY.unit) + ": " + (metricY.less ? "lower" : "higher") + " is better. " +
        metricX.label + ": " + (metricX.less ? "less" : "more") + " is better. Click a design to use it.",
      { x: withUnit(metricX.label, metricX.unit) },
      {
        columns: ["On the front"].concat(_.map(described, "title"), withUnit(metricX.label, metricX.unit), withUnit(metricY.label, metricY.unit)),
        rows: _.map(front, function(mark) {
          const values = summary.designs[mark.index].values;
          return [mark.label].concat(
            _.map(described, function(parameter, i) { return parameter.format(values[i]); }), formatValue(mark.x), formatValue(mark.y)
          );
        })
      },
      function(i) { useDesign(summary, described, marks[i].index); }
    ));
  }
  render();
}

// Shows the designs of a sweep.
function showSweepData(analysis, onCompare) {
  const summary = analysis.result.summary;
  const described = describeParameters(summary);
  const shown = _.filter(METRICS, function(metric) {
    return _.some(summary.designs, function(result) { return metricValue(metric, result) !== null; });
  });
  const suffix = { h: "_h", "%": "_pct", kg: "_kg" };
  const columns = [{ title: "Design", key: "design" }].concat(
    _.map(described, function(parameter) { return { title: parameter.title, key: parameter.key }; }),
    _.map(shown, function(metric) {
      return { title: withUnit(metric.label, metric.unit), key: metric.key + (suffix[metric.unit] || ""), format: formatPlain };
    }),
    [{ title: "Notes", key: "notes" }]
  );
  const costKeys = ["development", "production", "launch", "operations", "total", "units", "launches"];
  showResultsTable({
    title: "Design Sweep",
    columns: columns,
    rows: _.map(summary.designs, function(result, i) {
      const row = { design: i + 1, notes: describeNotes(result) };
      _.forEach(described, function(parameter, k) {
        const text = parameter.format(result.values[k]);
        row[parameter.key] = isFinite(text) && text !== "" ? Number(text) : text;
      });
      _.forEach(shown, function(metric) { row[metric.key + (suffix[metric.unit] || "")] = metricValue(metric, result); });
      return row;
    }),
    filename: "design-sweep",
    note: "Metrics are of the " + formatNumber(summary.points, 0) + " points of the region, by all satellites. Mean times count only " +
      "the points with one, so compare them with the region observed. Masses" +
      (_.some(shown, { key: "cost" }) ? " and costs" : "") + " count only the satellites that vary. Click a row to use its design.",
    summary: function(container) { renderSweepSummary(container, summary, described); },
    onCompare: onCompare,
    onRowClick: function(row) { useDesign(summary, described, row.design - 1); },
    extras: _.some(shown, { key: "cost" }) ? [{
      label: "Costs CSV",
      filename: "design-sweep-costs.csv",
      columns: ["design"].concat(costKeys),
      rows: _.map(summary.designs, function(result, i) {
        return [i + 1].concat(_.map(costKeys, function(key) { return _.get(result, "size.cost." + key); }));
      })
    }] : []
  });
}

// (as numbers without separators sort in the table)
function formatPlain(value) {
  return Number(Number(value).toPrecision(4)).toString();
}

// Sets up this module once the page has loaded (see main.js).
function setupSweep() {
  $("#sweep-add").click(addParameter);
  $("#sweep-costs-enabled").change(function() {
    $("#sweep-costs-options").toggle($(this).is(":checked"));
  });
  renderCosts();
  onDesignChange(updateParameters);
}

// --- Analysis type ---

// Gets the best value (by `_.min` or `_.max`) of a metric of the designs of a
// sweep, if any has one.
function bestDesign(summary, path, best) {
  return best(_.reject(_.map(summary.designs, path), _.isNil));
}

export const SWEEP = {
  label: "Design Sweep",
  description: "Coverage, size, and cost of every combination of values of parameters of the design, such as altitudes " +
    "and numbers of satellites, to find those that trade off best.",
  region: true,
  grid: true,
  animated: false,
  endpoint: "/analyze/sweep",
  readInputs: function(base) {
    return readSweep(base, getPointsSpec(), readEventResponse());
  },
  writeInputs: function(request) {
    writeSweep(request);
    writeEventResponse(request.event_response);
  },
  showData: showSweepData,
  // (the best of the designs, by each metric)
  runMetrics: {
    rows: [
      { label: "Designs", value: function(s) { return s.designs.length; }, kind: "count" },
      { label: "Largest region observed", value: function(s) { return bestDesign(s, "metrics.observed", _.max); }, kind: "share" },
      { label: "Shortest mean revisit time", value: function(s) { return bestDesign(s, "metrics.revisit", _.min); }, kind: "duration" },
      { label: "Shortest mean response time", optional: true, value: function(s) { return bestDesign(s, "metrics.response", _.min); }, kind: "duration" },
      { label: "Lowest cost", optional: true, value: function(s) { return bestDesign(s, "size.cost.total", _.min); }, kind: "number" },
      { label: "Points", value: function(s) { return s.points; }, kind: "count" }
    ]
  },
  // (its summary has all of its results)
  showsSavedRuns: true,
  setup: setupSweep
};
