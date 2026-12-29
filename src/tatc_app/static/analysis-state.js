// The state of the Analysis tab that its other modules share: the selected type of
// analysis, its period, and the latest results. It knows the types only as they
// are defined (see analysis-types.js), so the modules of types may use it.

import { fromDateTimeInput } from "./index.js";

// The latest results: {type, result, taskId, payload, design, duration}, or null.
export let analysisResult = null;

export function setAnalysisResult(result) {
  analysisResult = result;
}

let analyses = {};

// Defines the types of analyses (`ANALYSES` of analysis-types.js).
export function defineAnalyses(types) {
  analyses = types;
}

export function getAnalysisType() {
  return $("#analysis-type").val();
}

// The selected type of `ANALYSES` (with no properties before the page is set up).
export function selectedAnalysis() {
  return analyses[getAnalysisType()] || {};
}

export function getAnalysisPeriod() {
  const start = fromDateTimeInput($("#analysis-start").val());
  const end = new Date(start.getTime() + Number($("#analysis-duration").val()) * 86400e3);
  const animateEnd = new Date(Math.min(
    end.getTime(), start.getTime() + Number($("#analysis-animate").val()) * 3600e3
  ));
  return { start: start, end: end, animateEnd: animateEnd };
}

// --- Listeners ---

// Called as inputs change that choose which others show.
const inputListeners = [];

export function onAnalysisInputsChange(listener) {
  inputListeners.push(listener);
}

export function refreshAnalysisInputs() {
  _.forEach(inputListeners, function(listener) { listener(); });
}
