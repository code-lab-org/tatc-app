// Soundings of the atmosphere, and how they cover a region.

import { histogramChart } from "../charts.js";
import { formatShare, formatValue } from "../index.js";
import { appendTable, statTile } from "../summary.js";
import { COVERAGE_TERMS } from "../terms.js";
import { coverageDisplayModes, coverageRunMetrics, renderCoverageSummary, showCoverageData } from "./coverage-results.js";
import { InputError, inputNumber, readEventResponse, readGrid, readMemberValue, readSufficiency, writeEventResponse, writeMemberValue, writeSufficiency } from "./options.js";
import { rangeFromZero } from "./results.js";

const SOUNDING_KINDS = {
  limb: "Limb scans",
  occultation: "Occultations",
  reflectometry: "Reflections"
};

// Renders the summary of an analysis of soundings in a container: their numbers,
// where and when they are, and how they cover the region.
function renderSoundingSummary(container, summary) {
  const counts = summary.soundings;
  renderCoverageSummary(container, summary, COVERAGE_TERMS.soundings);
  const root = $(container).children(".summary");
  root.children(".summary-tiles").first().prepend(
    statTile("Soundings each day", formatValue(counts.per_day), "within the region"),
    statTile("Soundings", counts.in_region.toLocaleString(), counts.in_region < counts.total
      ? "within the region, of " + counts.total.toLocaleString() + " anywhere" : "over the analysis period")
  );
  const charts = root.children(".summary-charts").first();
  if (counts.in_region > 0) {
    const bands = counts.latitude_shares.length;
    const hours = counts.local_time_shares.length;
    charts.append(
      histogramChart({
        edges: _.map(_.range(bands + 1), function(i) { return -90 + 180 * i / bands; }),
        shares: counts.latitude_shares
      }, "Soundings by latitude", "Within the region", "Latitude",
      { unit: { label: "°", seconds: 1 }, of: "soundings", ticks: [-90, -60, -30, 0, 30, 60, 90] }),
      histogramChart({
        edges: _.map(_.range(hours + 1), function(i) { return 24 * i / hours; }),
        shares: counts.local_time_shares
      }, "Soundings by local time of day", "Local (mean solar) time, within the region", "Local time",
      { unit: { label: "h", seconds: 1 }, of: "soundings", ticks: [0, 6, 12, 18, 24] })
    );
  }
  const sources = $("<div>").insertAfter(charts).append(
    $("<div>").addClass("summary-section-title").text("Soundings of each instrument")
  );
  const rising = _.some(counts.sources, { kind: "occultation" });
  appendTable(sources, ["Satellite", "Instrument", "Kind", "Soundings", "Within the region"].concat(rising ? ["Rising"] : []),
    _.map(_.orderBy(counts.sources, "soundings", "desc"), function(s) {
      return [
        s.satellite, s.instrument, SOUNDING_KINDS[s.kind], s.soundings.toLocaleString(), s.in_region.toLocaleString()
      ].concat(rising ? [s.kind == "occultation" && s.soundings ? formatShare(s.rising / s.soundings) : "–"] : []);
    }));
  root.append($("<p>").addClass("small text-muted mb-0").text(
    "A point is sounded by each sounding within " + formatValue(counts.radius / 1000) + " km of it. " +
    "Soundings that overlap in time count once in times between soundings."
  ));
}

// The CSV file of the soundings of a result.
function soundingExtras(soundings) {
  const epoch = new Date(soundings.epoch).getTime();
  return [{
    label: "Soundings CSV",
    filename: "soundings.csv",
    columns: ["satellite", "instrument", "kind", "time", "latitude_deg", "longitude_deg", "transmitter", "direction"],
    rows: _.map(soundings.time, function(time, i) {
      const source = soundings.sources[soundings.source[i]];
      return [
        source.satellite, source.instrument, source.kind, new Date(epoch + time * 1000).toISOString(),
        soundings.latitude[i], soundings.longitude[i], soundings.transmitters[soundings.transmitter[i]] || "",
        { 0: "setting", 1: "rising" }[soundings.rising[i]] || ""
      ];
    })
  }];
}

export const SOUNDINGS = {
  label: "Soundings",
  description: "Radio occultations, limb scans, and reflections of navigation signals by the checked sounders, " +
    "and how they cover a grid of points. Animates soundings accumulating, or shows final statistics.",
  region: true,
  grid: true,
  sounders: true,
  endpoint: "/analyze/soundings",
  readInputs: function(base) {
    const radius = Number($("#soundings-radius").val());
    const step = Number($("#soundings-step").val());
    if (!(radius > 0 && radius <= 2000)) {
      throw new InputError("The radius of a sounding must be positive, up to 2000 km.");
    }
    if (!(Number.isInteger(step) && step >= 1 && step <= 3600)) {
      throw new InputError("The step of reflections must be a whole number of seconds from 1 to 3600.");
    }
    return _.assign(base, readGrid(), {
      radius: radius * 1000,
      reflection_step: step,
      sufficiency: readSufficiency(),
      event_response: readEventResponse(),
      member_value: readMemberValue()
    });
  },
  writeInputs: function(request) {
    $("#soundings-radius").val(inputNumber((request.radius || 250e3) / 1000));
    $("#soundings-step").val(inputNumber(request.reflection_step || 60));
    writeSufficiency(request.sufficiency);
    writeEventResponse(request.event_response);
    writeMemberValue(request.member_value);
  },
  showData: function(analysis, onCompare) {
    showCoverageData(analysis, onCompare, {
      title: "Sounding Statistics",
      note: "Statistics of the soundings within the radius of each point over the analysis period. Those that overlap in time count once in times sounded.",
      columns: [{ title: "Soundings", key: "soundings" }],
      values: function(p) { return { soundings: p.soundings }; },
      renderSummary: renderSoundingSummary,
      extras: soundingExtras(analysis.result.soundings)
    });
  },
  displayModes: [{
    value: "soundings", label: "Soundings within the radius (final)", unit: "",
    property: "soundings",
    range: rangeFromZero("soundings")
  }].concat(coverageDisplayModes(COVERAGE_TERMS.soundings, "sounding")),
  runMetrics: {
    rows: [
      { label: "Soundings each day", value: function(s) { return s.soundings.per_day; }, kind: "number" },
      { label: "Soundings in the region", value: function(s) { return s.soundings.in_region; }, kind: "count" },
      { label: "Radius of a sounding", value: function(s) { return s.soundings.radius; }, kind: "length" }
    ].concat(coverageRunMetrics(COVERAGE_TERMS.soundings).rows)
  }
};
