// Terms of the results of analyses (data only, so it imports
// no other module of the app: other modules use it as they load).

// What answers an event (`answer`, as "time from an event to ..."), and how
// observations that last count (`detail`), by the type of analysis whose
// results assess event response.
export const RESPONSE_TERMS = {
  coverage: {
    answer: "the next observation",
    detail: "Events that begin during an observation are answered at once."
  },
  coincidence: {
    answer: "the next coincidence",
    detail: "Events that begin during a coincidence are answered at once."
  },
  soundings: {
    answer: "the next sounding",
    detail: "Events that begin during a sounding are answered at once."
  },
  latency: {
    answer: "the delivery of an observation",
    detail: "Each observation counts once, at its midpoint, however long it lasts: " +
      "times are overestimated for satellites that observe a point for hours, as from geostationary orbit."
  }
};

// The terms of the results of coverage-like analyses, by type: of the
// observations of points (coverage), of their coincident observations
// (coincidence), or of the soundings near them (soundings), whose results have
// the same statistics.
export const COVERAGE_TERMS = {
  coverage: {
    observed: "Region observed",
    revisited: "Observed twice or more",
    twice: "observed at least twice",
    neverTwice: "no point is observed twice",
    revisit: "Mean revisit time",
    revisitAxis: "Mean revisit",
    revisitPoints: "Points observed at least twice",
    access: "Mean access time",
    accessDetail: "per observation of observed points",
    curveTitle: "Share of the region observed so far",
    curveSubtitle: "Observed at least once",
    curveColumn: "Observed",
    samples: "Observations"
  },
  // (the area curves of the swath coverage of a region)
  region: {
    curveTitle: "Share of the region's area observed so far",
    curveSubtitle: "Within a swath at least once",
    curveColumn: "Observed"
  },
  // (the curve of the data stored onboard in a data flow)
  storage: {
    curveTitle: "Data stored onboard",
    curveSubtitle: "All satellites",
    curveColumn: "Stored",
    tooltip: "stored at"
  },
  regionCommon: {
    curveTitle: "Share of the region's area observed in common so far",
    curveSubtitle: "Within coincident swaths of two satellites at least once",
    curveColumn: "In common"
  },
  soundings: {
    observed: "Region sounded",
    revisited: "Sounded twice or more",
    twice: "sounded at least twice",
    neverTwice: "no point is sounded twice",
    revisit: "Mean time between soundings",
    revisitAxis: "Mean time between soundings",
    revisitPoints: "Points sounded at least twice",
    access: "Mean sounding duration",
    accessDetail: "of points sounded, joining soundings that overlap in time",
    curveTitle: "Share of the region sounded so far",
    curveSubtitle: "At least one sounding within the radius",
    curveColumn: "Sounded",
    samples: "Times sounded"
  },
  coincidence: {
    observed: "Region with coincidences",
    revisited: "With two or more",
    twice: "with at least two",
    neverTwice: "no point has two coincidences",
    revisit: "Mean time between coincidences",
    revisitAxis: "Mean time between coincidences",
    revisitPoints: "Points with at least two coincidences",
    access: "Mean coincidence duration",
    accessDetail: "per coincidence of points with one",
    curveTitle: "Share of the region with a coincidence so far",
    curveSubtitle: "At least one coincidence",
    curveColumn: "With a coincidence",
    samples: "Coincidences"
  }
};
