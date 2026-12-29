// The types of analyses of the Analysis tab (`ANALYSES`, in the order of its
// select), each of a module of its own. To add one, list it here, and add its
// panels to index.html (`.analysis-panel`, and a `.legend-mode` select if it has
// display modes). Each has:
//
// - `label` and `description`, and the `endpoint` that runs it.
// - `region`: whether it analyzes a region (or a function that tests it, if it may),
//   and `grid`: whether it samples a grid of points and cells of the region (or else
//   analyzes the region itself, shown by its outline).
// - `sounders`: whether it takes the sounders of satellites, or else (by default)
//   their other instruments.
// - `readInputs(base)`: adds its inputs to those shared by all analyses (see
//   `getBasePayload`) to give its request, throwing an `InputError` if invalid.
// - `writeInputs(request)`: sets its inputs from a request, as of a saved run.
// - `showData(analysis, onCompare)`: shows its results (see `analysisResult`).
//
// and, optionally:
//
// - `animated`: `false` if the viewer does not animate its results.
// - `displayModes`: the modes of a layer of targets (points and cells colored by a
//   metric), in the order of their select. An animated mode computes the value of
//   each point at a time from the layer (`pointValue(i, t, layer)`), and a final mode
//   shows a (scaled) `property` of each point and cell.
//   `range(features, analysis, layer)` gives the default color scale range, and
//   `reverse` maps small values to the bright end (for example, short revisit
//   times). Modes of `sufficiency`, `sampleSize`, `eventResponse`, or a `deadline`
//   show only for results that assess them.
// - `runMetrics`: the `rows` of the comparison of runs, if its results have a summary
//   (the first is the headline metric, shown in the list of runs): {label,
//   value(summary), kind} (a share, duration, number, length in meters, volume in
//   bits, or count), and whether a row is `optional` (shown only if a run has a
//   value). `curveTerms` are those of the curve of its summary, if not by its type
//   (see `COVERAGE_TERMS`).
// - `showsSavedRuns`: whether the summaries of saved runs suffice for `showData`.
// - `targets`: what target points are to it ("requests" or "sites"), if named.
// - `mapSites()`: what to show on the map while editing: {stations (their color),
//   relays, targets, platforms}.
// - `legend` (its element) and `updateLegend(result)`: a legend of its results.
// - `updatePanels()`: shows the panels that its inputs choose among.
// - `setup()`: sets up its inputs once the page has loaded.

import { ACCESS } from "./analyses/access.js";
import { COINCIDENCE } from "./analyses/coincidence.js";
import { COVERAGE } from "./analyses/coverage.js";
import { LATENCY } from "./analyses/latency.js";
import { MATCHUPS } from "./analyses/matchups.js";
import { SOUNDINGS } from "./analyses/soundings.js";
import { SWATHS } from "./analyses/swaths.js";
import { SWEEP } from "./analyses/sweep.js";
import { TASKING } from "./analyses/tasking.js";
import { defineAnalyses } from "./analysis-state.js";

export const ANALYSES = {
  coverage: COVERAGE,
  coincidence: COINCIDENCE,
  swaths: SWATHS,
  soundings: SOUNDINGS,
  latency: LATENCY,
  sweep: SWEEP,
  tasking: TASKING,
  matchups: MATCHUPS,
  access: ACCESS
};
defineAnalyses(ANALYSES);
