// Coverage and revisit of a region.

import { COVERAGE_TERMS } from "../terms.js";
import { coverageDisplayModes, coverageRunMetrics, showCoverageData } from "./coverage-results.js";
import { readEventResponse, readGrid, readMemberValue, readSampleSize, readSufficiency, writeEventResponse, writeMemberValue, writeSampleSize, writeSufficiency } from "./options.js";

export const COVERAGE = {
  label: "Coverage and Revisit",
  description: "Observations of a grid of points (and cells) by the checked instruments of the checked satellites. " +
    "Animates observations accumulating over the analysis period, or shows final revisit statistics.",
  region: true,
  grid: true,
  endpoint: "/analyze/coverage",
  readInputs: function(base) {
    return _.assign(base, readGrid(), {
      sufficiency: readSufficiency(),
      sample_size: readSampleSize(),
      event_response: readEventResponse(),
      member_value: readMemberValue()
    });
  },
  writeInputs: function(request) {
    writeSufficiency(request.sufficiency);
    writeSampleSize(request.sample_size);
    writeEventResponse(request.event_response);
    writeMemberValue(request.member_value);
  },
  showData: function(analysis, onCompare) {
    showCoverageData(analysis, onCompare, {
      title: "Coverage Statistics",
      accessTitle: "Mean access (s)",
      note: "Statistics of each point over the analysis period. Overlapping observations by several satellites count once."
    });
  },
  displayModes: coverageDisplayModes(COVERAGE_TERMS.coverage, "observation"),
  runMetrics: coverageRunMetrics(COVERAGE_TERMS.coverage)
};
