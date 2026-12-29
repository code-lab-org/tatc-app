// Coincident observations of a region by several satellites.

import { COVERAGE_TERMS } from "../terms.js";
import { coverageDisplayModes, coverageRunMetrics, showCoverageData } from "./coverage-results.js";
import { InputError, inputNumber, readEventResponse, readGrid, readMemberValue, readSampleSize, readSufficiency, writeEventResponse, writeMemberValue, writeSampleSize, writeSufficiency } from "./options.js";

// Reads the options of coincident observations.
function readCoincidence() {
  const minPlatforms = Number($("#coincidence-min").val());
  const minutes = Number($("#coincidence-difference").val());
  if (!(Number.isInteger(minPlatforms) && minPlatforms >= 2 && minPlatforms <= 20)) {
    throw new InputError("The number of platforms at once must be a whole number from 2 to 20.");
  }
  if (!(minutes >= 0)) {
    throw new InputError("The maximum time difference must not be negative.");
  }
  return {
    min_platforms: minPlatforms,
    max_time_difference: minutes * 60,
    instantaneous: $("#coincidence-instantaneous").is(":checked"),
    platforms: $("#coincidence-platforms").val()
  };
}

// Sets the inputs of coincident observations from a request.
function writeCoincidence(request) {
  $("#coincidence-min").val(request.min_platforms || 2);
  $("#coincidence-difference").val(inputNumber((request.max_time_difference || 0) / 60));
  $("#coincidence-instantaneous").prop("checked", Boolean(request.instantaneous));
  $("#coincidence-platforms").val(request.platforms || "members");
}

export const COINCIDENCE = {
  label: "Coincident Observations",
  description: "Periods when several of the checked satellites (or satellites and constellations) observe a point of the grid at once, " +
    "as for cross-calibration or multi-sensor matchups. Animates coincidences accumulating, or shows final statistics.",
  region: true,
  grid: true,
  endpoint: "/analyze/coincidence",
  readInputs: function(base) {
    return _.assign(base, readGrid(), {
      sufficiency: readSufficiency(),
      sample_size: readSampleSize(),
      event_response: readEventResponse(),
      member_value: readMemberValue()
    }, readCoincidence());
  },
  writeInputs: function(request) {
    writeCoincidence(request);
    writeSufficiency(request.sufficiency);
    writeSampleSize(request.sample_size);
    writeEventResponse(request.event_response);
    writeMemberValue(request.member_value);
  },
  showData: function(analysis, onCompare) {
    showCoverageData(analysis, onCompare, {
      title: "Coincidence Statistics",
      note: "Statistics of the coincident observations of each point over the analysis period: periods when enough platforms observe it at once."
    });
  },
  displayModes: coverageDisplayModes(COVERAGE_TERMS.coincidence, "coincidence"),
  runMetrics: coverageRunMetrics(COVERAGE_TERMS.coincidence)
};
