// Charts of the results of analyses: curves over time, histograms, scatter plots,
// and schedules, each with a table of its data. They are plain SVG, styled by the
// `summary-` classes of styles.css.

import { durationUnit, formatDuration, formatShare, formatValue } from "./index.js";
import { COVERAGE_TERMS } from "./terms.js";

const SVG_NS = "http://www.w3.org/2000/svg";

// chart geometry (SVG user units; charts scale to their container's width)
const CHART = { width: 520, height: 220, top: 14, right: 40, bottom: 36, left: 46 };
// the size of the plot area, within the margins
const PLOT = {
  width: CHART.width - CHART.left - CHART.right,
  height: CHART.height - CHART.top - CHART.bottom
};

// --- Axes ---

// Gets about `count` round tick values from 0 to (at least) a maximum.
function niceTicks(max, count) {
  if (!(max > 0)) {
    return [0, 1];
  }
  const rough = max / (count || 4);
  const power = Math.pow(10, Math.floor(Math.log10(rough)));
  const step = _.find([1, 2, 2.5, 5, 10], function(m) { return m * power >= rough; }) * power;
  return _.map(_.range(0, Math.ceil(max / step - 1e-9) + 1), function(i) { return i * step; });
}

// --- DOM helpers ---

function svgElement(name, attributes) {
  const element = document.createElementNS(SVG_NS, name);
  _.forEach(attributes, function(value, key) { element.setAttribute(key, value); });
  return element;
}

function svgText(text, attributes) {
  const element = svgElement("text", attributes);
  element.textContent = text;
  return element;
}

// Creates a chart card: a title, the SVG plot (with a tooltip), and a
// collapsible table of the chart's data.
function chartCard(title, subtitle, table) {
  const card = $("<div>").addClass("summary-chart");
  card.append($("<div>").addClass("summary-chart-title").text(title));
  if (subtitle) {
    card.append($("<div>").addClass("summary-chart-subtitle").text(subtitle));
  }
  const plot = $("<div>").addClass("summary-plot").appendTo(card);
  const svg = svgElement("svg", {
    viewBox: "0 0 " + CHART.width + " " + CHART.height,
    role: "img",
    "aria-label": title
  });
  plot.append(svg);
  const tooltip = $("<div>").addClass("summary-tooltip").attr("role", "status").hide().appendTo(plot);
  const details = $("<details>").addClass("summary-data").appendTo(card);
  details.append($("<summary>").text("Chart data"));
  const tableElement = $("<table>").addClass("table table-sm small mb-0").appendTo(details);
  tableElement.append($("<thead>").append($("<tr>").append(_.map(table.columns, function(column) {
    return $("<th>").text(column);
  }))));
  tableElement.append($("<tbody>").append(_.map(table.rows, function(row) {
    return $("<tr>").append(_.map(row, function(value) { return $("<td>").text(value); }));
  })));
  return { card: card, svg: svg, plot: plot, tooltip: tooltip };
}

// Shows the tooltip of a chart at a position (SVG units), with a value (the
// strong element) and a label.
function showTooltip(chart, x, y, value, label) {
  chart.tooltip.empty().append(
    $("<div>").addClass("summary-tooltip-value").text(value),
    $("<div>").addClass("summary-tooltip-label").text(label)
  ).show();
  const scale = chart.plot.width() / CHART.width || 1;
  const left = Math.min(x * scale + 10, chart.plot.width() - chart.tooltip.outerWidth());
  chart.tooltip.css({ left: Math.max(0, left) + "px", top: Math.max(0, y * scale - 48) + "px" });
}

// Gets the x-axis ticks (values with positions, by `x`) of round values of a
// quantity in a unit ({label, seconds}, the size of one unit), from 0 to a
// maximum.
function axisTicks(max, unit, x) {
  return _.map(_.filter(niceTicks(max / unit.seconds, 5), function(v) {
    return v * unit.seconds <= max * 1.0001;
  }), function(v) { return { x: x(v * unit.seconds), label: formatValue(v) }; });
}

// Draws the gridlines and y-axis labels (0 to `yMax`, as shares, or by
// `format`), and the x-axis labels at `xTicks` (values with positions).
function drawAxes(svg, yMax, yTicks, xTicks, xTitle, format) {
  const axes = svgElement("g", { class: "summary-axes" });
  _.forEach(yTicks, function(tick) {
    const y = CHART.top + PLOT.height * (1 - tick / yMax);
    axes.appendChild(svgElement("line", {
      x1: CHART.left, x2: CHART.left + PLOT.width, y1: y, y2: y, class: "summary-grid"
    }));
    axes.appendChild(svgText(format ? format(tick) : formatShare(tick), {
      x: CHART.left - 6, y: y + 4, "text-anchor": "end", class: "summary-tick"
    }));
  });
  _.forEach(xTicks, function(tick) {
    axes.appendChild(svgText(tick.label, {
      x: tick.x, y: CHART.top + PLOT.height + 16, "text-anchor": "middle", class: "summary-tick"
    }));
  });
  axes.appendChild(svgText(xTitle, {
    x: CHART.left + PLOT.width / 2, y: CHART.height - 4, "text-anchor": "middle", class: "summary-axis-title"
  }));
  svg.appendChild(axes);
}

// Adds the overlay over the plot of a line chart that tracks the pointer and
// moves along the plot with the arrow keys (by `step`, a fraction of its
// width, or 10 times that with shift): calls `show(fraction)`, from 0 at the
// left of the plot to 1 at the right, as it moves (from the right when first
// focused), and `hide()` as it leaves.
function addPlotOverlay(chart, label, step, show, hide) {
  const overlay = svgElement("rect", {
    x: CHART.left, y: CHART.top, width: PLOT.width, height: PLOT.height,
    fill: "transparent", tabindex: 0, "aria-label": label
  });
  chart.svg.appendChild(overlay);
  let current = 1;
  function move(fraction) {
    current = Math.max(0, Math.min(1, fraction));
    show(current);
  }
  overlay.addEventListener("pointermove", function(event) {
    const box = chart.svg.getBoundingClientRect();
    const svgX = (event.clientX - box.left) * CHART.width / box.width;
    move((svgX - CHART.left) / PLOT.width);
  });
  overlay.addEventListener("pointerleave", hide);
  overlay.addEventListener("focus", function() { move(current); });
  overlay.addEventListener("blur", hide);
  overlay.addEventListener("keydown", function(event) {
    const delta = (event.shiftKey ? 10 : 1) * step;
    if (event.key == "ArrowRight") { move(current + delta); event.preventDefault(); }
    if (event.key == "ArrowLeft") { move(current - delta); event.preventDefault(); }
  });
}

// --- Charts ---

// Line (and area) chart of the share of the region observed over time, with
// a crosshair and tooltip that snap to the nearest sample. For a curve of other
// values (as its `shares`), `options` give their maximum (`max`) and `format`.
export function coverageChart(curve, terms, options) {
  terms = terms || COVERAGE_TERMS.coverage;
  const format = (options && options.format) || formatShare;
  const yTicks = options ? niceTicks(options.max) : [0, 0.25, 0.5, 0.75, 1];
  const yMax = _.last(yTicks);
  const duration = _.last(curve.times) || 1;
  const unit = durationUnit(duration);
  const rows = _.map(_.range(0, curve.times.length, Math.max(1, Math.floor(curve.times.length / 20))), function(i) {
    return [formatValue(curve.times[i] / unit.seconds), format(curve.shares[i])];
  });
  const chart = chartCard(
    terms.curveTitle,
    terms.curveSubtitle + ", since the start of the analysis",
    { columns: ["Time (" + unit.label + ")", terms.curveColumn], rows: rows }
  );
  const x = function(t) { return CHART.left + PLOT.width * t / duration; };
  const y = function(share) { return CHART.top + PLOT.height * (1 - share / yMax); };
  const xTicks = axisTicks(duration, unit, x);
  drawAxes(chart.svg, yMax, yTicks, xTicks, "Time since start (" + unit.label + ")", format);

  const points = _.map(curve.times, function(t, i) { return [x(t), y(curve.shares[i])]; });
  const line = _.map(points, function(p, i) { return (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1); }).join("");
  chart.svg.appendChild(svgElement("path", {
    d: line + "L" + x(duration) + "," + y(0) + "L" + x(0) + "," + y(0) + "Z", class: "summary-area"
  }));
  chart.svg.appendChild(svgElement("path", { d: line, class: "summary-line" }));
  // direct label of the final value at the end of the line
  const end = _.last(points);
  chart.svg.appendChild(svgText(format(_.last(curve.shares)), {
    x: end[0] + 6, y: end[1] + 4, class: "summary-end-label"
  }));

  // crosshair and marker at the sample nearest the pointer (keys step by
  // samples)
  const crosshair = svgElement("line", { y1: CHART.top, y2: CHART.top + PLOT.height, class: "summary-crosshair", visibility: "hidden" });
  const marker = svgElement("circle", { r: 4, class: "summary-marker", visibility: "hidden" });
  chart.svg.appendChild(crosshair);
  chart.svg.appendChild(marker);
  const samples = Math.max(1, points.length - 1);
  addPlotOverlay(chart, terms.curveTitle + " over time (use the arrow keys)", 1 / samples, function(fraction) {
    const i = Math.min(Math.round(fraction * samples), points.length - 1);
    const p = points[i];
    crosshair.setAttribute("x1", p[0]);
    crosshair.setAttribute("x2", p[0]);
    crosshair.setAttribute("visibility", "visible");
    marker.setAttribute("cx", p[0]);
    marker.setAttribute("cy", p[1]);
    marker.setAttribute("visibility", "visible");
    showTooltip(chart, p[0], p[1], format(curve.shares[i]),
      (terms.tooltip || "observed by") + " " + formatDuration(curve.times[i], unit));
  }, function() {
    crosshair.setAttribute("visibility", "hidden");
    marker.setAttribute("visibility", "hidden");
    chart.tooltip.hide();
  });
  return chart.card;
}

// Column chart of a histogram: the shares of points (or of another
// `options.of`, such as samples) in equal-width bins of a statistic, each
// column with its own hover and focus tooltip. The axis is labeled by `axis`
// in a unit (`options.unit`: {label, seconds}, the size of one unit in the
// histogram's values; by default, a unit of durations in seconds), at round values
// from zero or at `options.ticks`.
export function histogramChart(histogram, title, subtitle, axis, options) {
  options = options || {};
  const of = options.of || "points";
  const minEdge = histogram.edges[0];
  const maxEdge = _.last(histogram.edges);
  const unit = options.unit || durationUnit(maxEdge);
  const bins = _.map(histogram.shares, function(share, i) {
    return { from: histogram.edges[i], to: histogram.edges[i + 1], share: share };
  });
  const binLabel = function(bin) {
    return formatValue(bin.from / unit.seconds) + (minEdge < 0 ? " to " : "–") + formatValue(bin.to / unit.seconds) + " " + unit.label;
  };
  const chart = chartCard(title, subtitle, {
    columns: [axis + " (" + unit.label + ")", "Share of " + of],
    rows: _.map(bins, function(bin) { return [binLabel(bin), formatShare(bin.share)]; })
  });
  const yTicks = niceTicks(_.max(histogram.shares) || 1, 4);
  const yMax = _.last(yTicks);
  const x = function(seconds) { return CHART.left + PLOT.width * (seconds - minEdge) / (maxEdge - minEdge); };
  const y = function(share) { return CHART.top + PLOT.height * (1 - share / yMax); };
  const xTicks = options.ticks
    ? _.map(options.ticks, function(value) { return { x: x(value), label: formatValue(value / unit.seconds) }; })
    : axisTicks(maxEdge, unit, x);
  drawAxes(chart.svg, yMax, yTicks, xTicks, axis + " (" + unit.label + ")");

  const slot = PLOT.width / bins.length;
  // columns at most 24 units wide, with a 2-unit gap between neighbors
  const width = Math.min(24, slot - 2);
  _.forEach(bins, function(bin, i) {
    const left = CHART.left + i * slot + (slot - width) / 2;
    const top = y(bin.share);
    const height = CHART.top + PLOT.height - top;
    if (height > 0) {
      // rounded at the data end (top), square at the baseline
      const r = Math.min(4, height, width / 2);
      chart.svg.appendChild(svgElement("path", {
        d: "M" + left + "," + (top + height) + "V" + (top + r) +
          "Q" + left + "," + top + " " + (left + r) + "," + top +
          "H" + (left + width - r) +
          "Q" + (left + width) + "," + top + " " + (left + width) + "," + (top + r) +
          "V" + (top + height) + "Z",
        class: "summary-bar",
        "data-bin": i
      }));
    }
    // the hit target is the whole slot, taller and wider than the column
    const hit = svgElement("rect", {
      x: CHART.left + i * slot, y: CHART.top, width: slot, height: PLOT.height,
      fill: "transparent", tabindex: 0,
      "aria-label": binLabel(bin) + ": " + formatShare(bin.share) + " of " + of
    });
    const highlight = function(on) {
      $(chart.svg).find(".summary-bar[data-bin='" + i + "']").toggleClass("hover", on);
      if (on) {
        showTooltip(chart, CHART.left + (i + 0.5) * slot, top, formatShare(bin.share), "of " + of + ", " + binLabel(bin));
      } else {
        chart.tooltip.hide();
      }
    };
    hit.addEventListener("pointerenter", function() { highlight(true); });
    hit.addEventListener("pointerleave", function() { highlight(false); });
    hit.addEventListener("focus", function() { highlight(true); });
    hit.addEventListener("blur", function() { highlight(false); });
    chart.svg.appendChild(hit);
  });
  return chart.card;
}

// Gets the share of a coverage curve at a time (the latest sample at or
// before it), or null past the end of its analysis period.
function curveShareAt(curve, t) {
  if (t > _.last(curve.times) + 1e-6) {
    return null;
  }
  const i = _.sortedLastIndex(curve.times, t + 1e-6) - 1;
  return curve.shares[Math.max(0, i)];
}

// Line chart comparing the share of the region observed over time of
// several runs (`series`: {name, color, curve}), with a legend, end labels
// where they do not collide, and a crosshair whose tooltip lists every run.
export function comparisonChart(series, terms) {
  terms = terms || COVERAGE_TERMS.coverage;
  const duration = _.max(_.map(series, function(s) { return _.last(s.curve.times); })) || 1;
  const unit = durationUnit(duration);
  const times = _.range(0, 11).map(function(i) { return duration * i / 10; });
  const chart = chartCard(
    terms.curveTitle,
    terms.curveSubtitle + ", since the start of each analysis",
    {
      columns: ["Time (" + unit.label + ")"].concat(_.map(series, "name")),
      rows: _.map(times, function(t) {
        return [formatValue(t / unit.seconds)].concat(_.map(series, function(s) {
          const share = curveShareAt(s.curve, t);
          return share === null ? "–" : formatShare(share);
        }));
      })
    }
  );
  if (series.length > 1) {
    const legend = $("<div>").addClass("summary-legend");
    _.forEach(series, function(s) {
      legend.append($("<span>").addClass("summary-legend-item").append(
        $("<span>").addClass("summary-line-key").css("background", s.color),
        $("<span>").text(s.name)
      ));
    });
    chart.plot.before(legend);
  }
  const x = function(t) { return CHART.left + PLOT.width * t / duration; };
  const y = function(share) { return CHART.top + PLOT.height * (1 - share); };
  const xTicks = axisTicks(duration, unit, x);
  drawAxes(chart.svg, 1, [0, 0.25, 0.5, 0.75, 1], xTicks, "Time since start (" + unit.label + ")");

  const ends = [];
  _.forEach(series, function(s, k) {
    const d = _.map(s.curve.times, function(t, i) {
      return (i ? "L" : "M") + x(t).toFixed(1) + "," + y(s.curve.shares[i]).toFixed(1);
    }).join("");
    chart.svg.appendChild(svgElement("path", { d: d, class: "summary-line", style: "stroke:" + s.color }));
    ends.push({
      series: k, t: _.last(s.curve.times),
      x: x(_.last(s.curve.times)), y: y(_.last(s.curve.shares)), label: formatShare(_.last(s.curve.shares))
    });
  });
  // end labels, skipping any that would collide with one already placed or
  // sit on another run's line (the legend and tooltip identify every run)
  const placed = [];
  _.forEach(ends, function(end) {
    const onLabel = _.some(placed, function(p) { return Math.abs(p.x - end.x) < 40 && Math.abs(p.y - end.y) < 14; });
    const onLine = _.some(series, function(s, k) {
      if (k === end.series) {
        return false;
      }
      // the other line beside the label (just past the end of this one)
      const share = curveShareAt(s.curve, Math.min(end.t + duration * 0.02, _.last(s.curve.times)));
      return _.last(s.curve.times) > end.t && share !== null && Math.abs(y(share) - end.y) < 10;
    });
    if (onLabel || onLine) {
      return;
    }
    placed.push(end);
    chart.svg.appendChild(svgText(end.label, { x: end.x + 6, y: end.y + 4, class: "summary-end-label" }));
  });

  const crosshair = svgElement("line", { y1: CHART.top, y2: CHART.top + PLOT.height, class: "summary-crosshair", visibility: "hidden" });
  chart.svg.appendChild(crosshair);
  const markers = _.map(series, function(s) {
    const marker = svgElement("circle", { r: 4, class: "summary-marker", style: "fill:" + s.color, visibility: "hidden" });
    chart.svg.appendChild(marker);
    return marker;
  });
  addPlotOverlay(chart, "Shares observed over time (use the arrow keys)", 0.01, function(fraction) {
    const t = fraction * duration;
    crosshair.setAttribute("x1", x(t));
    crosshair.setAttribute("x2", x(t));
    crosshair.setAttribute("visibility", "visible");
    chart.tooltip.empty().append($("<div>").addClass("summary-tooltip-label").text(formatDuration(t, unit) + " since start"));
    _.forEach(series, function(s, k) {
      const share = curveShareAt(s.curve, t);
      markers[k].setAttribute("visibility", share === null ? "hidden" : "visible");
      if (share !== null) {
        markers[k].setAttribute("cx", x(t));
        markers[k].setAttribute("cy", y(share));
      }
      chart.tooltip.append($("<div>").addClass("summary-tooltip-row").append(
        $("<span>").addClass("summary-line-key").css("background", s.color),
        $("<span>").addClass("summary-tooltip-value").text(share === null ? "–" : formatShare(share)),
        $("<span>").addClass("summary-tooltip-label").text(s.name)
      ));
    });
    chart.tooltip.show();
    const scale = chart.plot.width() / CHART.width || 1;
    const left = Math.min(x(t) * scale + 12, chart.plot.width() - chart.tooltip.outerWidth());
    chart.tooltip.css({ left: Math.max(0, left) + "px", top: "0px" });
  }, function() {
    crosshair.setAttribute("visibility", "hidden");
    _.forEach(markers, function(m) { m.setAttribute("visibility", "hidden"); });
    chart.tooltip.hide();
  });
  return chart.card;
}

// Gets about `count` round tick values that span values (not from 0, as
// positions rather than lengths show them).
function spanTicks(values, count) {
  let min = _.min(values), max = _.max(values);
  if (min === max) {
    const margin = Math.abs(min) * 0.1 || 1;
    min -= margin;
    max += margin;
  }
  const step = niceTicks(max - min, count)[1];
  return _.map(_.range(Math.floor(min / step + 1e-9), Math.ceil(max / step - 1e-9) + 1), function(i) { return i * step; });
}

// Formats a tick, in thousands or millions if large.
function formatTick(value) {
  return Math.abs(value) >= 10000
    ? value.toLocaleString(undefined, { notation: "compact", maximumFractionDigits: 1 })
    : formatValue(value);
}

// Scatter chart of designs by two metrics, with the Pareto front (joined by a
// line) over the others in gray, and those that break a constraint hollow.
// `marks` are {x, y, front, broken, label, details}, `axes` the titles of `x` and
// `y`, and `table` the data below the chart. Points are read by the pointer
// (nearest) or the arrow keys, and `onSelect(i)` is called for one clicked (or on
// Enter).
export function scatterChart(marks, title, subtitle, axes, table, onSelect) {
  const chart = chartCard(title, subtitle, table);
  const legend = $("<div>").addClass("summary-legend");
  _.forEach([
    ["summary-dot-front", "On the front", _.some(marks, "front")],
    ["summary-dot-other", "Others", _.some(marks, function(m) { return !m.front && !m.broken; })],
    ["summary-dot-broken", "Breaks a constraint", _.some(marks, "broken")]
  ], function(item) {
    if (item[2]) {
      const key = svgElement("svg", { width: 12, height: 12, "aria-hidden": "true" });
      key.appendChild(svgElement("circle", { cx: 6, cy: 6, r: 4.5, class: "summary-dot " + item[0] }));
      legend.append($("<span>").addClass("summary-legend-item").append(key, $("<span>").text(item[1])));
    }
  });
  chart.plot.before(legend);
  const xTicks = spanTicks(_.map(marks, "x"), 5);
  const yTicks = spanTicks(_.map(marks, "y"), 4);
  const position = function(value, ticks) { return (value - ticks[0]) / (_.last(ticks) - ticks[0]); };
  const x = function(value) { return CHART.left + PLOT.width * position(value, xTicks); };
  const y = function(value) { return CHART.top + PLOT.height * (1 - position(value, yTicks)); };
  const grid = svgElement("g", { class: "summary-axes" });
  _.forEach(yTicks, function(tick) {
    grid.appendChild(svgElement("line", { x1: CHART.left, x2: CHART.left + PLOT.width, y1: y(tick), y2: y(tick), class: "summary-grid" }));
    grid.appendChild(svgText(formatTick(tick), { x: CHART.left - 6, y: y(tick) + 4, "text-anchor": "end", class: "summary-tick" }));
  });
  _.forEach(xTicks, function(tick) {
    grid.appendChild(svgText(formatTick(tick), { x: x(tick), y: CHART.top + PLOT.height + 16, "text-anchor": "middle", class: "summary-tick" }));
  });
  grid.appendChild(svgText(axes.x, {
    x: CHART.left + PLOT.width / 2, y: CHART.height - 4, "text-anchor": "middle", class: "summary-axis-title"
  }));
  chart.svg.appendChild(grid);

  const front = _.sortBy(_.filter(marks, "front"), ["x", "y"]);
  chart.svg.appendChild(svgElement("path", {
    d: _.map(front, function(m, i) { return (i ? "L" : "M") + x(m.x).toFixed(1) + "," + y(m.y).toFixed(1); }).join(""),
    class: "summary-front"
  }));
  // the front is drawn last, over the others
  _.forEach(_.sortBy(marks, [function(m) { return m.front ? 2 : m.broken ? 0 : 1; }]), function(m) {
    chart.svg.appendChild(svgElement("circle", {
      cx: x(m.x), cy: y(m.y), r: m.front ? 5 : 4,
      class: "summary-dot " + (m.front ? "summary-dot-front" : m.broken ? "summary-dot-broken" : "summary-dot-other")
    }));
  });

  const ring = svgElement("circle", { r: 8, class: "summary-dot-ring", visibility: "hidden" });
  chart.svg.appendChild(ring);
  const overlay = svgElement("rect", {
    x: CHART.left - 3, y: CHART.top - 6, width: PLOT.width + 9, height: PLOT.height + 9,
    fill: "transparent", tabindex: 0, "aria-label": title + " (use the arrow keys to read designs, and Enter to use one)"
  });
  chart.svg.appendChild(overlay);
  const order = _.sortBy(_.range(marks.length), [function(i) { return marks[i].x; }, function(i) { return marks[i].y; }]);
  let current = null;
  function show(i) {
    current = i;
    const m = marks[i];
    ring.setAttribute("cx", x(m.x));
    ring.setAttribute("cy", y(m.y));
    ring.setAttribute("visibility", "visible");
    showTooltip(chart, x(m.x), y(m.y), m.label, m.details[0]);
    _.forEach(_.tail(m.details), function(detail) {
      chart.tooltip.append($("<div>").addClass("summary-tooltip-label").text(detail));
    });
    // (above the point, or below it at the top of the plot)
    const scale = chart.plot.width() / CHART.width || 1;
    const above = y(m.y) * scale - chart.tooltip.outerHeight() - 12;
    chart.tooltip.css("top", (above >= 0 ? above : y(m.y) * scale + 14) + "px");
  }
  function hide() {
    current = null;
    ring.setAttribute("visibility", "hidden");
    chart.tooltip.hide();
  }
  overlay.addEventListener("pointermove", function(event) {
    const box = chart.svg.getBoundingClientRect();
    const scale = CHART.width / box.width;
    const px = (event.clientX - box.left) * scale;
    const py = (event.clientY - box.top) * scale;
    const distance = function(i) { return Math.hypot(x(marks[i].x) - px, y(marks[i].y) - py); };
    const nearest = _.minBy(_.range(marks.length), distance);
    overlay.style.cursor = distance(nearest) <= 24 ? "pointer" : "";
    if (distance(nearest) <= 24) {
      show(nearest);
    } else {
      hide();
    }
  });
  overlay.addEventListener("pointerleave", hide);
  overlay.addEventListener("blur", hide);
  overlay.addEventListener("click", function() {
    if (current !== null) {
      onSelect(current);
    }
  });
  overlay.addEventListener("keydown", function(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step) {
      const next = current === null ? (step > 0 ? 0 : order.length - 1) : order.indexOf(current) + step;
      show(order[_.clamp(next, 0, order.length - 1)]);
      event.preventDefault();
    } else if (event.key == "Enter" && current !== null) {
      onSelect(current);
    }
  });
  return chart.card;
}

// the most satellites whose schedules show, and the geometry of their chart (SVG
// user units, except that its height grows with its rows)
const MAX_SCHEDULE_ROWS = 30;
const SCHEDULE = { width: 860, row: 18, top: 6, right: 12, bottom: 36, left: 120 };

// Merges intervals ([start, end]) that overlap.
function mergeIntervals(intervals) {
  const merged = [];
  _.forEach(_.sortBy(intervals, 0), function(interval) {
    const last = _.last(merged);
    if (last && interval[0] <= last[1]) {
      last[1] = Math.max(last[1], interval[1]);
    } else {
      merged.push(interval.slice());
    }
  });
  return merged;
}

// Chart of the schedules of satellites over a period (seconds), a row for each:
// `rows` are {name, opportunities: [[start, end]], images: [{start, end, label,
// detail}]}. Images are read by the pointer (nearest) or the arrow keys, and
// `onSelect(image)` is called for one clicked (or on Enter).
export function scheduleChart(rows, duration, onSelect) {
  const unit = durationUnit(duration);
  const shown = _.take(rows, MAX_SCHEDULE_ROWS);
  const images = _.sortBy(_.flatMap(shown, function(row, r) {
    return _.map(row.images, function(image) { return { row: r, image: image }; });
  }), "image.start");
  const chart = chartCard("Schedule",
    "Images of each satellite, since the start of the analysis" +
    (rows.length > shown.length ? " (the first " + shown.length + " of " + rows.length + " satellites)" : ""),
    {
      columns: ["Satellite", "Request", "Start (" + unit.label + ")"],
      rows: _.map(images, function(m) { return [shown[m.row].name, m.image.label, (m.image.start / unit.seconds).toFixed(2)]; })
    });
  chart.card.addClass("summary-schedule");
  const legend = $("<div>").addClass("summary-legend");
  _.forEach([["summary-image", "Image"], ["summary-opportunity", "Could image a request"]], function(item) {
    const key = svgElement("svg", { width: 12, height: 12, "aria-hidden": "true" });
    key.appendChild(svgElement("rect", { x: 0, y: 1, width: 12, height: 10, class: item[0] }));
    legend.append($("<span>").addClass("summary-legend-item").append(key, $("<span>").text(item[1])));
  });
  chart.plot.before(legend);

  const height = shown.length * SCHEDULE.row;
  const width = SCHEDULE.width - SCHEDULE.left - SCHEDULE.right;
  chart.svg.setAttribute("viewBox", "0 0 " + SCHEDULE.width + " " + (SCHEDULE.top + height + SCHEDULE.bottom));
  const x = function(t) { return SCHEDULE.left + width * _.clamp(t / duration, 0, 1); };
  const y = function(r) { return SCHEDULE.top + r * SCHEDULE.row; };
  _.forEach(axisTicks(duration, unit, x), function(tick) {
    chart.svg.appendChild(svgElement("line", { x1: tick.x, x2: tick.x, y1: SCHEDULE.top, y2: y(shown.length), class: "summary-grid" }));
    chart.svg.appendChild(svgText(tick.label, { x: tick.x, y: y(shown.length) + 16, "text-anchor": "middle", class: "summary-tick" }));
  });
  chart.svg.appendChild(svgText("Time since start (" + unit.label + ")", {
    x: SCHEDULE.left + width / 2, y: y(shown.length) + 32, "text-anchor": "middle", class: "summary-axis-title"
  }));
  // bars of a row (at least 2 units wide, as images last seconds of days)
  const bars = function(intervals, r, inset, least) {
    return _.map(intervals, function(interval) {
      const left = x(interval[0]);
      return "M" + left.toFixed(1) + "," + (y(r) + inset) + "h" + Math.max(least, x(interval[1]) - left).toFixed(1) +
        "V" + (y(r + 1) - inset) + "H" + left.toFixed(1) + "Z";
    }).join("");
  };
  _.forEach(shown, function(row, r) {
    const label = svgText(_.truncate(row.name, { length: 18 }), {
      x: SCHEDULE.left - 8, y: y(r) + SCHEDULE.row / 2 + 4, "text-anchor": "end", class: "summary-tick"
    });
    chart.svg.appendChild(label);
    chart.svg.appendChild(svgElement("path", { d: bars(mergeIntervals(row.opportunities), r, 1, 2), class: "summary-opportunity" }));
    chart.svg.appendChild(svgElement("path", {
      d: bars(_.map(row.images, function(image) { return [image.start, image.end]; }), r, 5, 2), class: "summary-image"
    }));
  });

  const marker = svgElement("rect", { width: 6, height: SCHEDULE.row - 1, class: "summary-dot-ring", visibility: "hidden" });
  chart.svg.appendChild(marker);
  const overlay = svgElement("rect", {
    x: SCHEDULE.left, y: SCHEDULE.top, width: width, height: height, fill: "transparent", tabindex: 0,
    "aria-label": "Schedule of images (use the arrow keys to read images, and Enter to see one)"
  });
  chart.svg.appendChild(overlay);
  let current = null;
  function show(i) {
    current = i;
    const m = images[i];
    const left = x(m.image.start);
    marker.setAttribute("x", left - 2);
    marker.setAttribute("y", y(m.row) + 0.5);
    marker.setAttribute("visibility", "visible");
    chart.tooltip.empty().append(
      $("<div>").addClass("summary-tooltip-value").text(m.image.label),
      _.map([shown[m.row].name + ", " + formatDuration(m.image.start, unit) + " since start", m.image.detail], function(text) {
        return $("<div>").addClass("summary-tooltip-label").text(text);
      })
    ).show();
    const scale = chart.plot.width() / SCHEDULE.width || 1;
    const above = y(m.row) * scale - chart.tooltip.outerHeight() - 6;
    chart.tooltip.css({
      left: Math.max(0, Math.min(left * scale + 10, chart.plot.width() - chart.tooltip.outerWidth())) + "px",
      top: (above >= 0 ? above : y(m.row + 1) * scale + 6) + "px"
    });
  }
  function hide() {
    current = null;
    marker.setAttribute("visibility", "hidden");
    chart.tooltip.hide();
  }
  overlay.addEventListener("pointermove", function(event) {
    const box = chart.svg.getBoundingClientRect();
    const scale = SCHEDULE.width / box.width;
    const px = (event.clientX - box.left) * scale;
    const row = Math.floor(((event.clientY - box.top) * scale - SCHEDULE.top) / SCHEDULE.row);
    const distance = function(i) { return Math.abs((x(images[i].image.start) + x(images[i].image.end)) / 2 - px); };
    const nearest = _.minBy(_.filter(_.range(images.length), function(i) { return images[i].row === row; }), distance);
    const near = nearest !== undefined && distance(nearest) <= 12;
    overlay.style.cursor = near ? "pointer" : "";
    if (near) {
      show(nearest);
    } else {
      hide();
    }
  });
  overlay.addEventListener("pointerleave", hide);
  overlay.addEventListener("blur", hide);
  overlay.addEventListener("click", function() {
    if (current !== null) {
      onSelect(images[current].image);
    }
  });
  overlay.addEventListener("keydown", function(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step && images.length) {
      const next = current === null ? (step > 0 ? 0 : images.length - 1) : current + step;
      show(_.clamp(next, 0, images.length - 1));
      event.preventDefault();
    } else if (event.key == "Enter" && current !== null) {
      onSelect(images[current].image);
    }
  });
  return chart.card;
}
