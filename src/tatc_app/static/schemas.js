// Declarative specifications of the space-domain schemas of the TAT-C library
// (version 3.12): satellites and constellations, orbits, and instruments, with
// the units of form fields and their conversion to the library's SI units.
//
// Field properties:
//   key:      property path in the schema object (e.g. "ascending_node.time")
//   label:    form label
//   type:     number | integer | text | select | checkbox | datetime | time |
//             duration | durations | points | choices | tle | omm | note
//   unit:     unit displayed in the form
//   scale:    SI value per form unit (default 1), e.g. 1000 for km -> m
//   min, max, step: input constraints (form units)
//   default:  default value (SI units), or a function returning it
//   optional: if true, a blank input removes the property (library default)
//   placeholder: text of a blank optional input (default "(default)")
//   options:  for selects, a list of {value, label} (values may be any JSON), and
//             for choices (a list of any number of them)
//   showIf:   optional function(object) to show the field conditionally
//   help:     optional tooltip
//   get, set: optional functions get(object) and set(object, value) of a
//             value that is not a property itself (`undefined` for a blank
//             optional input)
//
// Durations are lists of numbers, and points one "latitude, longitude" (and
// optionally elevation, in meters) a line.
//
// Specs with `jsonOnly` have no form: their objects are edited in the JSON
// tab of the satellite dialog.

import { fromDateTimeInput, toDateTimeInput } from "./index.js";
import { elementsToOmm, ommToElements } from "./omm.js";

// placeholder elements (of the ISS in 2021) for a new TLE orbit, to replace
// with current elements (for example, from CelesTrak)
const DEFAULT_TLE = [
  "1 25544U 98067A   21156.30527927  .00003432  00000-0  70541-4 0  9993",
  "2 25544  51.6455  41.4969 0003508  68.0432  78.3395 15.48957534286754"
];

// the same placeholder elements as an orbit mean-elements message (OMM), for
// a new general perturbations orbit
const DEFAULT_OMM = {
  OBJECT_NAME: "ISS (ZARYA)", OBJECT_ID: "1998-067A", EPOCH: "2021-06-05T07:19:36.128928",
  MEAN_MOTION: 15.48957534, ECCENTRICITY: 0.0003508, INCLINATION: 51.6455, RA_OF_ASC_NODE: 41.4969,
  ARG_OF_PERICENTER: 68.0432, MEAN_ANOMALY: 78.3395, EPHEMERIS_TYPE: 0, CLASSIFICATION_TYPE: "U",
  NORAD_CAT_ID: 25544, ELEMENT_SET_NO: 999, REV_AT_EPOCH: 28675, BSTAR: 7.0541e-5,
  MEAN_MOTION_DOT: 3.432e-5, MEAN_MOTION_DDOT: 0
};

function defaultEpoch() {
  const date = new Date();
  date.setUTCHours(0, 0, 0, 0);
  return date.toISOString();
}

const ANGLE = { unit: "°", step: "any" };
const SUNLIT_OPTIONS = [
  { value: null, label: "(Any)" },
  { value: true, label: "Sunlit" },
  { value: false, label: "Eclipse" }
];

const EPOCH_FIELD = { key: "epoch", label: "Epoch (UTC)", type: "datetime", default: defaultEpoch };
const RAAN_FIELD = _.assign({ key: "right_ascension_ascending_node", label: "RAAN", type: "number", min: 0, max: 360, default: 0, help: "Right ascension of the ascending node" }, ANGLE);
const TA_FIELD = _.assign({ key: "true_anomaly", label: "True anomaly", type: "number", min: 0, max: 360, default: 0 }, ANGLE);
const INCLINATION_FIELD = _.assign({ key: "inclination", label: "Inclination", type: "number", min: 0, max: 180, default: 0 }, ANGLE);

export const ORBIT_SPECS = {
  tle: {
    label: "Two Line Elements (TLE)",
    fields: [{ key: "tle", label: "Two line elements", type: "tle", default: function() { return DEFAULT_TLE.slice(); } }]
  },
  // general perturbations orbits, edited as orbit mean-elements messages,
  // which (unlike TLE) support catalog numbers beyond 5 characters
  gp: {
    label: "Orbit Mean-Elements Message (OMM)",
    fields: [
      {
        key: "elements", label: "Orbit mean-elements message", type: "omm",
        default: function() { return ommToElements(JSON.stringify(DEFAULT_OMM)); },
        help: "OMM in JSON, CSV, XML, or KVN format (as from CelesTrak or Space-Track), with one or more element sets. "
          + "Catalog numbers beyond 339999, which SGP4 does not support, are replaced by 0."
      },
      { type: "note", label: "Other settings of general perturbations (GP) orbits, such as removing drag, are edited in the JSON tab." }
    ]
  },
  circular: {
    label: "Circular",
    fields: [
      EPOCH_FIELD,
      { key: "mean_altitude", label: "Altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 500e3 },
      INCLINATION_FIELD,
      RAAN_FIELD,
      TA_FIELD
    ]
  },
  sso: {
    label: "Sun Synchronous",
    fields: [
      EPOCH_FIELD,
      { key: "mean_altitude", label: "Altitude", type: "number", unit: "km", scale: 1000, min: 0, max: 5980, step: "any", default: 705e3 },
      { key: "equator_crossing_time", label: "Equator crossing", type: "time", default: "10:30:00", help: "Local solar time of the equator crossing" },
      { key: "equator_crossing_ascending", label: "Direction", type: "select", default: false, options: [{ value: true, label: "Ascending" }, { value: false, label: "Descending" }] },
      TA_FIELD
    ]
  },
  precessing: {
    label: "Precessing (drifting local time)",
    fields: [
      EPOCH_FIELD,
      { key: "mean_altitude", label: "Altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 500e3 },
      { key: "equator_crossing_time", label: "Equator crossing", type: "time", default: "10:30:00", help: "Local solar time of the equator crossing at the epoch" },
      { key: "equator_crossing_ascending", label: "Direction", type: "select", default: true, options: [{ value: true, label: "Ascending" }, { value: false, label: "Descending" }] },
      { key: "local_time_period", label: "Drift period", type: "duration", unit: "days", scale: 86400, min: 0, step: "any", default: 90 * 86400, help: "Time for the local time of the equator crossing to drift through 24 hours, which sets the inclination" },
      { key: "local_time_drift", label: "Drift", type: "select", default: "earlier", options: [{ value: "earlier", label: "Earlier" }, { value: "later", label: "Later" }], help: "Local times drift earlier for inclinations below that of a sun-synchronous orbit, and later above it" },
      TA_FIELD
    ]
  },
  keplerian: {
    label: "Keplerian",
    fields: [
      EPOCH_FIELD,
      { key: "semimajor_axis", label: "Semimajor axis", type: "number", unit: "km", scale: 1000, min: 6378, step: "any", default: 7000e3 },
      { key: "eccentricity", label: "Eccentricity", type: "number", min: 0, max: 0.999999, step: "any", default: 0 },
      INCLINATION_FIELD,
      _.assign({ key: "perigee_argument", label: "Perigee argument", type: "number", min: 0, max: 360, default: 0 }, ANGLE),
      RAAN_FIELD,
      TA_FIELD
    ]
  },
  geosynchronous: {
    label: "Geosynchronous",
    fields: [
      EPOCH_FIELD,
      _.assign({ key: "longitude", label: "Longitude", type: "number", min: -180, max: 180, default: -75 }, ANGLE),
      INCLINATION_FIELD
    ]
  },
  molniya: {
    label: "Molniya",
    fields: [
      EPOCH_FIELD,
      { key: "perigee_altitude", label: "Perigee altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 600e3 },
      { key: "northern_coverage", label: "Northern coverage", type: "checkbox", default: true },
      _.assign({ key: "inclination", label: "Inclination", type: "number", min: 0, max: 180, optional: true, help: "Blank for the critical inclination" }, ANGLE),
      RAAN_FIELD,
      TA_FIELD
    ]
  },
  tundra: {
    label: "Tundra",
    fields: [
      EPOCH_FIELD,
      { key: "perigee_altitude", label: "Perigee altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 25000e3 },
      { key: "northern_coverage", label: "Northern coverage", type: "checkbox", default: true },
      _.assign({ key: "inclination", label: "Inclination", type: "number", min: 0, max: 180, optional: true, help: "Blank for the critical inclination" }, ANGLE),
      RAAN_FIELD,
      TA_FIELD
    ]
  },
  repeat: {
    label: "Repeat Ground Track",
    fields: [
      { key: "revolutions", label: "Revolutions", type: "integer", min: 1, default: 233, help: "Orbital revolutions per repeat cycle" },
      { key: "days", label: "Days", type: "integer", min: 1, default: 16, help: "Days per repeat cycle" },
      _.assign({ key: "inclination", label: "Inclination", type: "number", min: 0, max: 180, optional: true, help: "Blank for a sun-synchronous orbit" }, ANGLE),
      { key: "ascending_node.time", label: "Node time (UTC)", type: "datetime", default: defaultEpoch, help: "Time of an ascending node" },
      _.assign({ key: "ascending_node.longitude", label: "Node longitude", type: "number", min: -180, max: 180, default: 0 }, ANGLE)
    ]
  }
};
const ALL_ORBITS = _.keys(ORBIT_SPECS);

// Whether the footprints of a streets-of-coverage constellation are sized by
// a minimum elevation angle (from which its swath width follows).
export function isSizedByElevation(system) {
  return _.isNumber(system.min_elevation_angle);
}

export const PLATFORM_SPECS = {
  satellite: { label: "Satellite", orbits: ALL_ORBITS, fields: [] },
  walker: {
    label: "Walker Constellation",
    orbits: ALL_ORBITS,
    fields: [
      { key: "configuration", label: "Configuration", type: "select", default: "delta", options: [{ value: "delta", label: "Delta" }, { value: "star", label: "Star" }] },
      { key: "number_satellites", label: "Satellites", type: "integer", min: 1, default: 4 },
      { key: "number_planes", label: "Planes", type: "integer", min: 1, default: 2 },
      { key: "distribution", label: "Uneven planes", type: "select", default: "fill", options: [{ value: "fill", label: "Fill each plane in turn" }, { value: "spread", label: "Spread over every plane" }], help: "If satellites do not divide evenly among planes: 5 satellites in 4 planes are 2 + 2 + 1 + 0 if filled in turn, or 2 + 1 + 1 + 1 if spread" },
      { key: "relative_spacing", label: "Relative spacing", type: "integer", min: 0, default: 0, help: "Walker phasing parameter (less than the number of planes)" },
      _.assign({ key: "seam_spacing", label: "Seam spacing", type: "number", min: 0, max: 180, optional: true, showIf: function(o) { return o.configuration == "star"; }, help: "Blank for uniform spacing" }, ANGLE)
    ]
  },
  train: {
    label: "Train Constellation",
    orbits: ALL_ORBITS,
    fields: [
      { key: "number_satellites", label: "Satellites", type: "integer", min: 1, default: 2 },
      { key: "interval", label: "Interval", type: "duration", unit: "min", scale: 60, min: 0, step: "any", default: 600 },
      { key: "repeat_ground_track", label: "Repeat ground track", type: "checkbox", default: true }
    ]
  },
  common_ground_track: {
    label: "Common Ground Track Constellation",
    orbits: ALL_ORBITS,
    fields: [
      { key: "delays", label: "Delays", type: "durations", unit: "min", scale: 60, default: [0, 600, 1800], help: "Time by which each satellite trails the orbit along its ground track, separated by commas (0 for a satellite in the orbit itself)" },
      { type: "note", label: "One satellite for each delay. Unlike those of a train, delays may be uneven. On a repeat ground track orbit, each satellite sees any place at the times of the others, shifted by their delays." }
    ]
  },
  mog: {
    label: "MOG Constellation",
    orbits: ["circular"],
    fields: [
      { key: "number_satellites", label: "Satellites", type: "integer", min: 1, default: 2 },
      { key: "parallel_axis", label: "Parallel axis", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 50e3 },
      { key: "transverse_axis", label: "Transverse axis", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 25e3 },
      { key: "clockwise", label: "Clockwise", type: "checkbox", default: true }
    ]
  },
  soc: {
    label: "Streets of Coverage (SOC) Constellation",
    orbits: ["circular"],
    fields: [
      {
        key: "footprint", label: "Footprint", type: "select",
        options: [{ value: "swath", label: "By swath width" }, { value: "elevation", label: "By elevation angle" }],
        help: "Size footprints by their width, or by the lowest elevation angle at which the ground sees a satellite",
        get: function(o) { return isSizedByElevation(o) ? "elevation" : "swath"; },
        set: function(o, value) {
          delete o.swath_width;
          delete o.min_elevation_angle;
          if (value == "elevation") {
            o.min_elevation_angle = 10;
          } else {
            o.swath_width = 2000e3;
          }
        }
      },
      { key: "swath_width", label: "Swath width", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 2000e3, showIf: function(o) { return !isSizedByElevation(o); } },
      _.assign({ key: "min_elevation_angle", label: "Min. elevation angle", type: "number", min: 0, max: 89.9, showIf: isSizedByElevation, help: "Lowest elevation angle at which the ground sees a satellite, such as that of user terminals" }, ANGLE),
      { key: "packing_distance", label: "Packing distance", type: "number", min: 0.01, max: 1, step: "any", default: 1, help: "Fraction of the footprint diameter between satellites" },
      { key: "polar", label: "Pattern", type: "select", default: null, options: [{ value: null, label: "Automatic" }, { value: true, label: "Polar" }, { value: false, label: "Inclined" }] }
    ]
  }
};

// Attitudes of a satellite's body (or of each member's), which rotate the
// views of its pointed and conical instruments.
const VELOCITY_FRAME_FIELD = {
  key: "velocity_frame", label: "Forward direction", type: "select", default: "earth_fixed",
  options: [{ value: "earth_fixed", label: "Along the ground track" }, { value: "inertial", label: "Along the orbit plane" }],
  help: "Along the ground track for a yaw-steered satellite, or along the orbit plane for one without yaw steering"
};
const YAW_FIELD = _.assign({ key: "yaw_angle", label: "Yaw", type: "number", min: -180, max: 180, default: 0, help: "About the nadir axis: positive turns the front to the left (180 to fly backward)" }, ANGLE);
const MAX_OFF_NADIR_FIELD = _.assign({ key: "max_off_nadir_angle", label: "Max. off-nadir", type: "number", min: 0.1, max: 89.9 }, ANGLE);

export const ATTITUDE_SPECS = {
  attitude: {
    label: "Fixed angles",
    fields: [
      _.assign({ key: "roll_angle", label: "Roll", type: "number", min: -180, max: 180, default: 0, help: "Positive tilts the view to the left of the direction of motion" }, ANGLE),
      _.assign({ key: "pitch_angle", label: "Pitch", type: "number", min: -180, max: 180, default: 0, help: "Positive tilts the view forward" }, ANGLE),
      YAW_FIELD,
      VELOCITY_FRAME_FIELD,
      { type: "note", label: "Angles that vary along the orbit, and intervals without observations, are edited in the JSON tab." }
    ]
  },
  target: {
    label: "Point at targets",
    fields: [
      { key: "targets", label: "Targets (latitude, longitude; one a line)", type: "points", default: [] },
      _.assign({}, MAX_OFF_NADIR_FIELD, { default: 30, help: "Largest angle from nadir at which the satellite points at a target" }),
      YAW_FIELD,
      VELOCITY_FRAME_FIELD,
      { type: "note", label: "Points at the target closest to nadir, and otherwise at nadir. Turns are instant: the time to slew is not modeled. Fields of regard should reach the maximum off-nadir angle." }
    ]
  },
  glint: {
    label: "Follow the sun glint",
    fields: [
      _.assign({}, MAX_OFF_NADIR_FIELD, { default: 60, help: "Largest angle from nadir at which the satellite points toward the glint" }),
      _.assign({ key: "offset_angle", label: "Offset", type: "number", min: 0, max: 89.9, default: 0, help: "Angle by which to point short of the glint, toward nadir" }, ANGLE),
      _.assign({ key: "min_solar_elevation", label: "Min. solar elev.", type: "number", min: 0, max: 89.9, default: 0, help: "Lowest solar elevation at the glint at which to point at it" }, ANGLE),
      YAW_FIELD,
      VELOCITY_FRAME_FIELD,
      { type: "note", label: "Points at the reflection of the Sun (the specular point) and, where it is out of reach, at nadir. Fields of regard should reach the maximum off-nadir angle." }
    ]
  }
};

const RESOURCE_FIELDS = [
  { key: "resources.mass", label: "Mass", type: "number", unit: "kg", min: 0, step: "any", optional: true, placeholder: "none", group: "resources", help: "Mass of the instrument, by a share of which to size a spacecraft without a dry mass (see Sizing)" },
  { key: "resources.power", label: "Power", type: "number", unit: "W", min: 0, step: "any", optional: true, placeholder: "none", group: "resources", help: "Power the instrument uses, for spacecraft sizing" }
];

// (the lighting constraints share a row)
const COMMON_INSTRUMENT_FIELDS = [
  { key: "min_access_time", label: "Min. access", type: "duration", unit: "s", min: 0, step: "any", default: 0 },
  { key: "req_target_sunlit", label: "Target", type: "select", default: null, options: SUNLIT_OPTIONS, group: "lighting" },
  { key: "req_self_sunlit", label: "Satellite", type: "select", default: null, options: SUNLIT_OPTIONS, group: "lighting" },
  _.assign({ key: "min_target_solar_elevation", label: "Min. solar elev.", type: "number", min: -90, max: 90, optional: true, group: "lighting" }, ANGLE),
  _.assign({ key: "max_target_solar_elevation", label: "Max. solar elev.", type: "number", min: -90, max: 90, optional: true, group: "lighting" }, ANGLE)
].concat(RESOURCE_FIELDS);

// --- Sounders ---

const SOUNDER_NOTE = { type: "note", label: "Has no view of targets: only analyses of soundings use it." };

// The navigation systems of the server's catalog whose signals a receiver
// tracks.
const CONSTELLATIONS_FIELD = {
  key: "constellations", label: "Signals received", type: "choices", default: ["gps", "galileo"],
  options: [
    { value: "gps", label: "GPS" }, { value: "galileo", label: "Galileo" },
    { value: "glonass", label: "GLONASS" }, { value: "beidou", label: "BeiDou" }
  ]
};

// Whether the share of occultations recorded of a receiver is one for all of
// them, or else one of each constellation (or of setting and rising ones).
function hasOneYield(receiver) {
  return !_.isPlainObject(receiver.recording_yield);
}

function hasYieldByConstellation(receiver) {
  return !hasOneYield(receiver) && !_.has(receiver.recording_yield, "setting") && !_.has(receiver.recording_yield, "rising");
}

// Whether a reflectometry receiver has one antenna with a simple beam (as it
// does by default).
function hasOneBeam(receiver) {
  const antennas = receiver.antennas || [];
  return antennas.length < 2 && !_.get(antennas, "0.pattern");
}

export const INSTRUMENT_SPECS = {
  instrument: {
    label: "Simple (field of regard)",
    fields: [
      _.assign({ key: "field_of_regard", label: "Field of regard", type: "number", min: 0, max: 360, default: 180 }, ANGLE)
    ].concat(COMMON_INSTRUMENT_FIELDS)
  },
  pointed: {
    label: "Pointed (field of view)",
    fields: [
      _.assign({ key: "cross_track_field_of_view", label: "Cross-track FOV", type: "number", min: 0, max: 180, default: 30, group: "fov" }, ANGLE),
      _.assign({ key: "along_track_field_of_view", label: "Along-track FOV", type: "number", min: 0, max: 180, default: 1, group: "fov", help: "Of the view at an instant. The swath of a swept instrument does not depend on it" }, ANGLE),
      _.assign({ key: "roll_angle", label: "Roll", type: "number", min: -180, max: 180, default: 0, group: "pointing" }, ANGLE),
      _.assign({ key: "pitch_angle", label: "Pitch", type: "number", min: -180, max: 180, default: 0, group: "pointing" }, ANGLE),
      { key: "is_rectangular", label: "Rectangular", type: "checkbox", default: false, group: "view" },
      // (new instruments are swept, so that their swaths have no gaps between
      // time steps, though the library's default is not)
      { key: "is_swept", label: "Swept along track", type: "checkbox", default: true, group: "view", help: "Observes without pause as the satellite moves, as a pushbroom imager or cross-track scanner does: footprints cover the whole of each time step. If not, each is the view at an instant, with gaps between them if the along-track field of view is narrower than the ground covered in a time step" },
      _.assign({ key: "field_of_regard", label: "Field of regard", type: "number", min: 0, max: 360, optional: true, help: "Blank for the default" }, ANGLE),
      // pixels, which size the ground samples (blank for one pixel across
      // the field of view)
      { key: "cross_track_pixels", label: "Cross-track pixels", type: "integer", min: 1, optional: true, group: "pixels", help: "Pixels across the cross-track field of view, which size ground samples (blank for 1)" },
      { key: "along_track_pixels", label: "Along-track pixels", type: "integer", min: 1, optional: true, group: "pixels", help: "Pixels across the along-track field of view (blank for 1)" },
      { key: "cross_track_oversampling", label: "Cross-track overlap", type: "number", unit: "%", scale: 0.01, max: 99, step: "any", optional: true, group: "oversampling", help: "Share of a pixel overlapping its neighbor across track (negative for a gap; blank for 0)" },
      { key: "along_track_oversampling", label: "Along-track overlap", type: "number", unit: "%", scale: 0.01, max: 99, step: "any", optional: true, group: "oversampling", help: "Share of a pixel overlapping its neighbor along track (negative for a gap; blank for 0)" },
      { key: "scan_period", label: "Scan period", type: "number", unit: "s", min: 0, step: "any", optional: true, help: "Seconds between scans of a scanning instrument, which space its samples along track (blank if not modeled)" }
    ].concat(COMMON_INSTRUMENT_FIELDS)
  },
  conical: {
    label: "Conical scan",
    fields: [
      _.assign({ key: "cone_angle", label: "Cone angle", type: "number", min: 0, max: 90, default: 45 }, ANGLE),
      _.assign({ key: "along_track_field_of_view", label: "Along-track FOV", type: "number", min: 0, max: 180, default: 1, help: "Width of the scanned arc on the ground along track, at an instant. Ground track swaths have no gaps even if it is narrow" }, ANGLE),
      _.assign({ key: "scan_center_azimuth", label: "Scan center", type: "number", min: -180, max: 180, default: 0, group: "scan" }, ANGLE),
      _.assign({ key: "scan_half_width", label: "Scan half-width", type: "number", min: 0, max: 180, default: 180, group: "scan" }, ANGLE),
      _.assign({ key: "field_of_regard", label: "Field of regard", type: "number", min: 0, max: 360, optional: true, help: "Blank for the default" }, ANGLE),
      // samples, which size the ground samples (if both are given)
      _.assign({ key: "beam_width", label: "Beam width", type: "number", min: 0, max: 90, optional: true, group: "samples", help: "Angular width of the beam (such as its half-power width), which sizes ground samples (blank if not modeled)" }, ANGLE),
      _.assign({ key: "scan_sample_spacing", label: "Sample spacing", type: "number", min: 0, max: 180, optional: true, group: "samples", help: "Scan azimuth between neighboring samples along the scanned arc (blank if not modeled)" }, ANGLE)
    ].concat(COMMON_INSTRUMENT_FIELDS)
  },
  occultation: {
    label: "Radio occultation (sounder)",
    sounder: true,
    fields: [
      SOUNDER_NOTE,
      _.assign({}, CONSTELLATIONS_FIELD, {
        // (a share recorded of each constellation is only of those tracked)
        set: function(o, constellations) {
          o.constellations = constellations;
          if (hasYieldByConstellation(o)) {
            o.recording_yield = _.zipObject(constellations, _.map(constellations, function(c) {
              return _.has(o.recording_yield, c) ? o.recording_yield[c] : 1;
            }));
          }
        }
      }),
      _.assign({ key: "max_yaw", label: "Max. yaw", type: "number", min: 0, max: 90, default: 65, help: "Largest angle of a transmitter from the satellite's velocity or anti-velocity, in the local horizontal plane" }, ANGLE),
      { key: "min_profile_duration", label: "Min. duration", type: "duration", unit: "s", min: 0, step: "any", default: 30, help: "Shortest occultation that counts" },
      { key: "sample_elevation", label: "Sample elevation", type: "number", unit: "km", scale: 1000, step: "any", default: -80000, help: "Elevation of the straight line between the satellites (without refraction, so below ground for the lower atmosphere) at which to locate each occultation" },
      { key: "recording_yield", label: "Recorded", type: "number", unit: "%", scale: 0.01, min: 0, max: 100, step: "any", optional: true, placeholder: "100", showIf: hasOneYield, help: "Share of occultations that give a profile, drawn at random (the same ones in every analysis)" },
      { type: "note", label: "The share of occultations recorded depends on the constellation or direction: edit it in the JSON tab.", showIf: function(o) { return !hasOneYield(o); } }
    ].concat(RESOURCE_FIELDS)
  },
  limb: {
    label: "Limb scan (sounder)",
    sounder: true,
    fields: [
      SOUNDER_NOTE,
      { key: "scan_elevations", label: "Scan elevations (km)", type: "numbers", scale: 1000, default: [10000, 30000, 50000, 70000, 90000], span: 4, help: "Tangent point elevations of the samples of a vertical scan" },
      _.assign({ key: "scan_azimuth", label: "View azimuth", type: "number", min: 0, max: 359.999, default: 0, help: "From the satellite's velocity: 0 forward, 90 to the left, 180 rearward" }, ANGLE),
      { key: "scan_duration", label: "Scan duration", type: "duration", unit: "s", min: 0, step: "any", default: 20 },
      { key: "cycle_period", label: "Scan every", type: "duration", unit: "s", min: 0, step: "any", optional: true, placeholder: "duration", help: "Time between the starts of scans (or of a cycle of several scans). Blank to scan without pause" },
      { key: "sample_elevation", label: "Sample elevation", type: "number", unit: "km", scale: 1000, step: "any", optional: true, placeholder: "middle", help: "Tangent point elevation at which to locate each scan (blank for the middle of its elevations)" },
      { type: "note", label: "Each cycle has several scans: edit them in the JSON tab.", showIf: function(o) { return !_.isEmpty(o.scans); } }
    ].concat(RESOURCE_FIELDS)
  },
  reflectometry: {
    label: "GNSS reflectometry (sounder)",
    sounder: true,
    fields: [
      SOUNDER_NOTE,
      CONSTELLATIONS_FIELD,
      { key: "max_reflections", label: "Reflections at once", type: "integer", min: 1, optional: true, placeholder: "4", help: "Most reflections tracked at once: those received best" },
      _.assign({ key: "max_incidence_angle", label: "Max. incidence", type: "number", min: 0, max: 90, default: 90, help: "Largest angle of a reflection from the surface's vertical" }, ANGLE),
      { key: "min_range_corrected_gain", label: "Min. corrected gain", type: "number", min: 0, step: "any", optional: true, placeholder: "0", help: "Least gain toward a reflection over the squares of its distances (meters) to both satellites, times 10^27, as CYGNSS defines it" },
      { key: "antennas.0.peak_gain", label: "Antenna gain", type: "number", unit: "dBi", step: "any", optional: true, placeholder: "13", group: "antenna", showIf: hasOneBeam },
      _.assign({ key: "antennas.0.beamwidth", label: "Beamwidth", type: "number", min: 0, max: 360, optional: true, placeholder: "60", group: "antenna", showIf: hasOneBeam, help: "Full width of the antenna's beam at half its power" }, ANGLE),
      _.assign({ key: "antennas.0.boresight_off_nadir", label: "Off nadir", type: "number", min: 0, max: 180, optional: true, placeholder: "0", group: "antenna", showIf: hasOneBeam, help: "Angle of the antenna's boresight from nadir" }, ANGLE),
      _.assign({ key: "antennas.0.boresight_azimuth", label: "Azimuth", type: "number", min: 0, max: 359.999, optional: true, placeholder: "0", group: "antenna", showIf: hasOneBeam, help: "Azimuth of the antenna's boresight from the satellite's velocity: 90 to the right" }, ANGLE),
      { type: "note", label: "Its several antennas, or measured gain patterns, are edited in the JSON tab.", showIf: function(o) { return !hasOneBeam(o); } }
    ].concat(RESOURCE_FIELDS)
  }
};

// Whether an instrument is a sounder: it has no view of targets, and only
// analyses of soundings use it.
export function isSounder(instrument) {
  return Boolean(specOf(INSTRUMENT_SPECS, instrumentType(instrument)).sounder);
}

// Fields (other than `type`) whose presence implies the type of an instrument
// without one (as the library infers it, written before the field existed).
const POINTED_KEYS = [
  "along_track_field_of_view", "along_track_oversampling", "along_track_pixels",
  "cross_track_field_of_view", "cross_track_oversampling", "cross_track_pixels",
  "is_rectangular", "is_swept", "pitch_angle", "pitch_angle_profile", "roll_angle",
  "roll_angle_profile", "scan_period", "velocity_frame", "view_geometry", "yaw_angle"
];
const CONICAL_KEYS = ["beam_width", "cone_angle", "scan_center_azimuth", "scan_half_width", "scan_sample_spacing"];
const IN_SITU_KEYS = ["radius"];

// Gets the type of an instrument: its `type` or, if omitted, the type its
// fields imply (as the library does).
export function instrumentType(instrument) {
  if (_.isString(instrument.type)) {
    return instrument.type;
  }
  function has(keys) {
    return _.some(keys, function(key) { return _.has(instrument, key); });
  }
  return has(IN_SITU_KEYS) ? "in_situ" : has(CONICAL_KEYS) ? "conical" : has(POINTED_KEYS) ? "pointed" : "instrument";
}

// Gets the spec of a type, or for a type without a form (such as an in-situ
// instrument, which only surface platforms carry), a spec to edit it in JSON.
export function specOf(specs, type) {
  return specs[type] || {
    label: String(type) + " (JSON only)",
    jsonOnly: true,
    orbits: ALL_ORBITS,
    fields: [{ type: "note", label: "This type has no form: edit it in the JSON tab." }]
  };
}

// The number of antennas of a ground station or relay satellite: a property of
// its communications, without which it links with any number at once.
const ANTENNAS_FIELD = {
  key: "communications", label: "Antennas", type: "integer", min: 1, optional: true, placeholder: "no limit",
  help: "Number of satellites it can receive from at once, for analyses of data volumes",
  get: function(o) { return o.communications ? o.communications.antennas || 1 : undefined; },
  set: function(o, antennas) {
    if (antennas !== undefined) {
      if (!(antennas >= 1)) {
        throw new Error("Enter at least one antenna.");
      }
      o.communications = _.assign({}, o.communications, { antennas: antennas });
    } else if (o.communications && !_.isEmpty(o.communications.receivers)) {
      throw new Error("A number is required, as its receivers are known.");
    } else {
      delete o.communications;
    }
  }
};

export const STATION_FIELDS = [
  { key: "name", label: "Name", type: "text", default: "Station" },
  _.assign({ key: "latitude", label: "Latitude", type: "number", min: -90, max: 90, default: 0 }, ANGLE),
  _.assign({ key: "longitude", label: "Longitude", type: "number", min: -180, max: 180, default: 0 }, ANGLE),
  { key: "elevation", label: "Ground elevation (above the ellipsoid)", type: "number", unit: "m", step: "any", default: 0 },
  _.assign({ key: "min_elevation_angle", label: "Min. elevation angle", type: "number", min: 0, max: 90, default: 5 }, ANGLE),
  { key: "min_access_time", label: "Min. access", type: "duration", unit: "s", min: 0, step: "any", default: 0 },
  ANTENNAS_FIELD,
  {
    type: "note", label: "Receives only the bands of its receivers, as cataloged.",
    showIf: function(station) { return station.communications && !_.isEmpty(station.communications.receivers); }
  }
];

// --- Data of satellites ---

function getTransmitters(system) {
  return (system.communications && system.communications.transmitters) || [];
}

// Gets the transmitter of a link: "downlink" (to ground stations) or
// "crosslink" (to relays).
function getTransmitter(system, link) {
  return _.find(getTransmitters(system), function(t) { return (t.link || "downlink") == link; });
}

// Whether the form can edit the transmitters of a system: at most one of each
// link, at a fixed rate rather than one of a link budget.
export function hasSimpleTransmitters(system) {
  const transmitters = getTransmitters(system);
  return _.every(transmitters, function(t) {
    return t.max_data_rate && _.isEmpty(t.modes) && !t.modem;
  }) && _.uniqBy(transmitters, function(t) { return t.link || "downlink"; }).length == transmitters.length;
}

// Sets the rate of a link, adding its transmitter in a band (or removing it, if
// undefined). The downlink rate of the resources of a system applies only
// without transmitters, so a transmitter replaces it.
function setTransmitterRate(system, link, band, rate) {
  const transmitters = getTransmitters(system).slice();
  const resourceRate = system.resources && system.resources.downlink_rate;
  if (resourceRate) {
    if (transmitters.length == 0 && link != "downlink") {
      transmitters.push({ type: "radio", link: "downlink", band: "X", max_data_rate: resourceRate });
    }
    delete system.resources.downlink_rate;
  }
  const transmitter = getTransmitter(system, link);
  if (rate === undefined) {
    _.pull(transmitters, transmitter);
  } else if (transmitter) {
    transmitter.max_data_rate = rate;
  } else {
    transmitters.push({ type: "radio", link: link, band: band, max_data_rate: rate });
  }
  system.communications = _.assign({}, system.communications, { transmitters: transmitters });
}

function rateField(link, band, label, help) {
  return {
    key: "communications.transmitters", label: label, type: "number", unit: "Mbit/s", scale: 1e6, min: 0, step: "any",
    optional: true, placeholder: "none", help: help, span: 2, showIf: hasSimpleTransmitters,
    get: function(system) {
      const transmitter = getTransmitter(system, link);
      if (transmitter) {
        return transmitter.max_data_rate;
      }
      return link == "downlink" && getTransmitters(system).length == 0
        ? _.get(system, "resources.downlink_rate") : undefined;
    },
    set: function(system, rate) {
      if (rate !== undefined && !(rate > 0)) {
        throw new Error("The rate must be positive (or blank).");
      }
      setTransmitterRate(system, link, band, rate);
    }
  };
}

function bandField(link, label) {
  return {
    key: "communications.transmitters", label: label, type: "select", span: 2,
    options: _.map(["S", "X", "Ku", "Ka"], function(band) { return { value: band, label: band + "-band" }; }),
    help: "Stations and relays of the catalog receive only the bands of their receivers; others receive any",
    showIf: function(system) { return hasSimpleTransmitters(system) && Boolean(getTransmitter(system, link)); },
    get: function(system) { return getTransmitter(system, link).band; },
    set: function(system, band) { getTransmitter(system, link).band = band; }
  };
}

// The data a satellite generates, stores, and sends (each satellite, of a
// constellation).
export const DATA_FIELDS = [
  { key: "communications.generation.rate", label: "Data rate", type: "number", unit: "Mbit/s", scale: 1e6, min: 0, step: "any", optional: true, placeholder: "of instruments", span: 2, help: "Rate at which data are generated. Blank for the total of the instruments, if cataloged" },
  { key: "communications.generation.duty_cycle", label: "Duty cycle", type: "number", unit: "%", scale: 0.01, min: 0, max: 100, step: "any", optional: true, placeholder: "100", help: "Share of the active time in which data are generated" },
  { key: "communications.generation.activity", label: "Active", type: "select", default: "always", options: [{ value: "always", label: "Always" }, { value: "sunlit", label: "In sunlight" }, { value: "day", label: "Over daylight" }], help: "When data are generated: always, while the satellite is sunlit, or while the point below it is in daylight" },
  { key: "resources.storage", label: "Storage", type: "number", unit: "GB", scale: 8e9, min: 0, step: "any", optional: true, placeholder: "no limit", span: 4, help: "Capacity of the data stored onboard, beyond which data generated are lost" },
  rateField("downlink", "X", "Downlink rate", "Rate of the downlink to ground stations"),
  bandField("downlink", "Downlink band"),
  rateField("crosslink", "Ka", "Rate to relays", "Rate of the link to relay satellites, if any"),
  bandField("crosslink", "Band to relays"),
  {
    type: "note", label: "Its transmitters have link budgets (or several share a link), which are edited in the JSON tab.",
    showIf: function(system) { return !hasSimpleTransmitters(system); }
  }
];

// --- Spacecraft sizing ---

// What is known of a spacecraft (of each satellite, of a constellation), from
// which to size it.
export const SPACECRAFT_FIELDS = [
  { key: "resources.dry_mass", label: "Dry mass", type: "number", unit: "kg", min: 0, step: "any", optional: true, placeholder: "none", help: "Mass without propellant" },
  { key: "resources.launch_mass", label: "Launch mass", type: "number", unit: "kg", min: 0, step: "any", optional: true, placeholder: "sized", help: "Mass with propellant, which the propellant needed must fit. Blank to add the propellant to the dry mass" },
  { key: "resources.power", label: "Power", type: "number", unit: "W", min: 0, step: "any", optional: true, placeholder: "none", help: "Power of the whole spacecraft" },
  { key: "resources.design_life", label: "Design life", type: "number", unit: "years", min: 0, max: 100, step: "any", optional: true, placeholder: "none" },
  { key: "resources.drag_area", label: "Drag area", type: "number", unit: "m²", min: 0, step: "any", optional: true, placeholder: "none", help: "Mean area facing the flow of air along the orbit" },
  { key: "resources.drag_coefficient", label: "Drag coefficient", type: "number", min: 0, step: "any", optional: true, placeholder: "2.2" },
  { key: "resources.specific_impulse", label: "Specific impulse", type: "number", unit: "s", min: 0, step: "any", optional: true, placeholder: "no propulsion", help: "Of its propulsion, which holds its orbit against drag and disposes of it" }
];

function getPowerSystem(sizing) {
  return _.get(sizing, "assumptions.power_system");
}

function powerSystemField(key, label, unit, options) {
  return _.assign({
    key: "assumptions.power_system." + key, label: label, type: "number", unit: unit, min: 0, step: "any",
    optional: true, placeholder: "required", showIf: getPowerSystem
  }, options);
}

// The assumptions by which to size every spacecraft of a design: an object of
// their `start` and `assumptions` (of the TAT-C library's SpacecraftSizing).
export const SIZING_FIELDS = [
  { key: "start", label: "Start of life (UTC)", type: "datetime", optional: true, help: "Blank for the epoch of each orbit. Matters only for a solar cycle, and to size solar arrays" },
  {
    key: "assumptions.activity", label: "Solar activity", type: "select",
    options: [
      { value: "low", label: "Low" }, { value: "moderate", label: "Moderate" }, { value: "high", label: "High" },
      { value: "cycle", label: "Solar cycle" }
    ],
    help: "Sets the density of the upper atmosphere. The cycle varies from low to high over 11 years, from a minimum in December 2019",
    get: function(sizing) {
      const activity = _.get(sizing, "assumptions.activity", "moderate");
      return _.isObject(activity) ? "cycle" : activity;
    },
    set: function(sizing, activity) {
      _.set(sizing, "assumptions.activity", activity == "cycle" ? {} : activity);
    }
  },
  {
    key: "assumptions.disposal", label: "Leave orbit after life", type: "select",
    options: [{ value: 25, label: "Within 25 years" }, { value: 5, label: "Within 5 years" }, { value: null, label: "No rule" }],
    help: "Longest time in orbit after the design life, below 2,000 km: 25 years by the international guideline (IADC, ISO 24113), or 5 by the rule of the US FCC and ESA's Zero Debris approach",
    get: function(sizing) {
      const disposal = _.get(sizing, "assumptions.disposal");
      return disposal === null ? null : _.get(disposal, "limit", 25);
    },
    set: function(sizing, limit) {
      _.set(sizing, "assumptions.disposal", limit === null ? null : { limit: limit });
    }
  },
  { key: "assumptions.injection_altitude", label: "Launch altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", optional: true, placeholder: "of its orbit", help: "Altitude at which the launch releases satellites, from which their propulsion reaches their orbit" },
  { key: "assumptions.other_delta_v", label: "Other maneuvers", type: "number", unit: "m/s", min: 0, step: "any", optional: true, placeholder: "0", help: "Velocity of other maneuvers, such as avoiding collisions" },
  { key: "assumptions.margin", label: "Velocity margin", type: "number", unit: "%", scale: 0.01, min: 0, step: "any", optional: true, placeholder: "0" },
  {
    key: "assumptions.power_system", label: "Solar arrays and battery", type: "select", span: 2,
    options: [{ value: false, label: "Not sized" }, { value: true, label: "Sized" }],
    get: function(sizing) { return Boolean(getPowerSystem(sizing)); },
    set: function(sizing, sized) {
      if (sized) {
        _.set(sizing, "assumptions.power_system", {});
      } else {
        _.unset(sizing, "assumptions.power_system");
      }
    }
  },
  powerSystemField("efficiency", "Array efficiency", "%", { scale: 0.01, max: 100, group: "arrays" }),
  powerSystemField("specific_power", "Array power", "W/kg", { group: "arrays", help: "Power of the arrays facing the sun at the start of life, per mass" }),
  powerSystemField("degradation", "Array loss", "%/year", { scale: 0.01, max: 99, placeholder: "0", group: "arrays", help: "Share of the arrays' power lost each year" }),
  powerSystemField("specific_energy", "Battery energy", "Wh/kg", { group: "battery" }),
  powerSystemField("depth_of_discharge", "Battery discharge", "%", { scale: 0.01, max: 100, group: "battery", help: "Share of the battery's capacity used in an eclipse" })
];

// The assumptions that stand in for values satellites do not give.
export const SIZING_DEFAULT_FIELDS = [
  { key: "assumptions.design_life", label: "Design life", type: "number", unit: "years", min: 0, max: 100, step: "any", optional: true, placeholder: "none" },
  { key: "assumptions.specific_impulse", label: "Specific impulse", type: "number", unit: "s", min: 0, step: "any", optional: true, placeholder: "no propulsion" },
  { key: "assumptions.ballistic_coefficient", label: "Mass per drag area", type: "number", unit: "kg/m²", min: 0, step: "any", optional: true, placeholder: "none", help: "Ballistic coefficient: the dry mass over the drag area times its drag coefficient, in place of a drag area" },
  { key: "assumptions.payload_mass_fraction", label: "Instruments' mass", type: "number", unit: "%", scale: 0.01, min: 0, max: 100, step: "any", optional: true, placeholder: "none", group: "payload", help: "Share of the dry mass that is its instruments', by which to size a dry mass (and the power system adds to it)" },
  { key: "assumptions.payload_power_fraction", label: "Instruments' power", type: "number", unit: "%", scale: 0.01, min: 0, max: 100, step: "any", optional: true, placeholder: "none", group: "payload", help: "Share of the power that its instruments use, by which to size a power" }
];

// Gets the labels of the fields of a power system that are required, but blank.
export function missingPowerSystemFields(sizing) {
  return _.map(_.filter(SIZING_FIELDS, function(field) {
    return field.placeholder == "required" && field.showIf(sizing) && _.get(sizing, field.key) === undefined;
  }), "label");
}

// --- Data relays ---

// The longitudes of the satellites of a relay, or null unless each is
// geosynchronous (as others may be in imported designs).
export function relayLongitudes(relay) {
  const longitudes = _.map(relay.satellites, function(satellite) {
    return satellite.orbit && satellite.orbit.type == "geosynchronous" ? Number(satellite.orbit.longitude) : NaN;
  });
  return _.every(longitudes, isFinite) ? longitudes : null;
}

function relaySatelliteSuffix(longitude) {
  return " (" + longitude + "°)";
}

// Sets the longitudes of the satellites of a relay, keeping those it has.
function setRelayLongitudes(relay, longitudes) {
  if (_.some(longitudes, function(longitude) { return Math.abs(longitude) > 180; })) {
    throw new Error("Longitudes are from -180 to 180 degrees.");
  }
  relay.satellites = _.map(_.uniq(longitudes), function(longitude) {
    return _.find(relay.satellites, function(satellite) { return Number(satellite.orbit.longitude) == longitude; }) || {
      type: "satellite",
      name: relay.name + relaySatelliteSuffix(longitude),
      orbit: { type: "geosynchronous", longitude: longitude }
    };
  });
}

// Renames a relay, and those of its satellites named after it.
export function renameRelay(relay, name) {
  relay.name = name;
  _.forEach(relay.satellites, function(satellite) {
    const suffix = relaySatelliteSuffix(satellite.orbit.longitude);
    if (_.endsWith(satellite.name, suffix)) {
      satellite.name = name + suffix;
    }
  });
}

export const RELAY_FIELDS = [
  { key: "name", label: "Name", type: "text" },
  _.assign({
    key: "longitudes", label: "Longitudes of geostationary satellites (separated by commas)", type: "numbers",
    showIf: relayLongitudes, get: relayLongitudes, set: setRelayLongitudes
  }, ANGLE),
  {
    type: "note", label: "Its satellites have other orbits, which are edited in an exported design file.",
    showIf: function(relay) { return !relayLongitudes(relay); }
  },
  { key: "min_grazing_altitude", label: "Min. grazing altitude", type: "number", unit: "km", scale: 1000, step: "any", default: 100e3, help: "Lowest altitude of the line of sight between a satellite and a relay satellite, such as to clear the atmosphere" },
  { key: "max_range", label: "Max. range", type: "number", unit: "km", scale: 1000, min: 0, step: "any", optional: true, help: "Blank for no limit" },
  { key: "min_access_time", label: "Min. access", type: "duration", unit: "s", min: 0, step: "any", default: 0 },
  _.assign({}, ANTENNAS_FIELD, { label: "Antennas of each satellite" }),
  {
    type: "note", label: "Receives only the bands of its receivers, as cataloged.",
    showIf: function(relay) { return relay.communications && !_.isEmpty(relay.communications.receivers); }
  }
];

export function createRelay(name) {
  const relay = _.assign({ name: name, satellites: [] }, createDefault({ fields: RELAY_FIELDS }));
  setRelayLongitudes(relay, [-120, 0, 120]);
  return relay;
}

// --- Design sweeps ---

// Whether a sweep can vary a field: a single number or time of an object.
function isSweepable(field, object) {
  return Boolean(field.key) && !field.get && _.includes(["number", "integer", "duration", "time"], field.type) &&
    (!field.showIf || field.showIf(object));
}

// Lists the parameters of a satellite or constellation that a sweep can vary:
// {path (in the system), group (where it is), instrument (its name, if of one),
// field}.
export function sweepParameters(system) {
  function list(group, prefix, fields, object, instrument) {
    return _.map(_.filter(fields, function(field) { return isSweepable(field, object); }), function(field) {
      return { path: prefix + field.key, group: group, instrument: instrument || null, field: field };
    });
  }
  const orbit = system.orbit || {};
  const platform = specOf(PLATFORM_SPECS, system.type);
  // (a sweep analyzes coverage, which sounders do not have)
  return _.flatten([
    list(platform.label, "", platform.fields, system),
    list("Orbit", "orbit.", specOf(ORBIT_SPECS, orbit.type).fields, orbit),
    _.flatten(_.map(system.instruments, function(instrument, i) {
      const name = instrument.name || "Instrument " + i;
      return isSounder(instrument) ? [] : list("Instrument: " + name, "instruments." + i + ".",
        specOf(INSTRUMENT_SPECS, instrumentType(instrument)).fields, instrument, name);
    })),
    list("Spacecraft", "", SPACECRAFT_FIELDS, system)
  ]);
}

// Formats values of a field, in its unit, as a list separated by commas.
export function formatFieldValues(field, values) {
  return _.map(_.reject(values, _.isNil), function(value) {
    return toFormValue(field, value);
  }).join(", ");
}

// The most values of a range (far more than a sweep can have).
const MAX_RANGE_VALUES = 1000;

// Lists the numbers of a range "start:end:step", with its end if a whole number
// of steps from its start.
function parseRange(text) {
  const parts = text.split(":");
  const numbers = _.map(parts, Number);
  if (parts.length != 3 || _.some(parts, function(part) { return part === ""; }) || !_.every(numbers, isFinite)) {
    throw new Error("Not a range (start:end:step, such as 400:800:50): " + text);
  }
  const [start, end, step] = numbers;
  if (step <= 0 || end < start) {
    throw new Error("A range goes up from its start to its end, by a step above 0: " + text);
  }
  // (with a tolerance, as steps such as 0.1 are not exact)
  const count = Math.floor((end - start) / step + 1e-6) + 1;
  if (count > MAX_RANGE_VALUES) {
    throw new Error("Too many values: " + text);
  }
  return _.times(count, function(i) { return Number((start + i * step).toPrecision(12)); });
}

// Parses values of a field, in its unit, from a list separated by commas or
// spaces, throwing an error if one is not valid. Numbers can be ranges
// ("400:800:50"), but not times, which have colons of their own.
export function parseFieldValues(field, text) {
  if (field.type == "time") {
    return _.map(_.filter(String(text).split(/[\s,;]+/), Boolean), function(part) {
      if (!/^([01]?\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(part)) {
        throw new Error("Not a time: " + part);
      }
      return _.padStart(part.length <= 5 ? part + ":00" : part, 8, "0");
    });
  }
  const parts = _.filter(String(text).trim().replace(/\s*:\s*/g, ":").split(/[\s,;]+/), Boolean);
  const numbers = _.flatMap(parts, function(part) {
    return _.includes(part, ":") ? parseRange(part) : parseNumbers(part);
  });
  return _.map(numbers, function(number) {
    if (field.type == "integer" && !Number.isInteger(number)) {
      throw new Error("Not a whole number: " + number);
    }
    return Number((number * (field.scale || 1)).toPrecision(12));
  });
}

function costField(key, label, options) {
  return _.assign({ key: key, label: label, type: "number", min: 0, step: "any", optional: true, placeholder: "0" }, options);
}

// The costs of a sweep (of the server's `SweepCosts`).
export const SWEEP_COST_FIELDS = [
  { key: "mission_years", label: "Mission", type: "number", unit: "years", min: 0, max: 100, step: "any", default: 5, help: "Years of operations from the first launch. Satellites with a shorter design life are replaced at its end" },
  { key: "learning_rate", label: "Learning rate", type: "number", unit: "%", scale: 0.01, min: 1, max: 100, step: "any", optional: true, placeholder: "100", help: "Cost of a unit relative to the unit built when half as many were, such as 90%. Blank if every unit costs the same" },
  costField("development", "Development", { help: "Once for each satellite or constellation that varies" }),
  costField("development_per_kg", "Development / kg", { help: "For each kg of the dry mass of a spacecraft" }),
  costField("first_unit", "First unit", { help: "Building the first spacecraft" }),
  costField("first_unit_per_kg", "First unit / kg", { help: "For each kg of the dry mass of a spacecraft" }),
  costField("per_launch", "Launch", { help: "Every orbit plane needs its own launch, or more by the limits below" }),
  costField("launch_per_kg", "Launch / kg", { help: "For each kg launched, such as of a rideshare" }),
  { key: "satellites_per_launch", label: "Satellites / launch", type: "integer", min: 1, optional: true, placeholder: "no limit", help: "Most satellites of a launch" },
  { key: "mass_per_launch", label: "Mass / launch", type: "number", unit: "kg", min: 0, step: "any", optional: true, placeholder: "no limit", help: "Most mass of a launch" },
  costField("operations_per_year", "Operations / year", { help: "For the whole mission" }),
  costField("operations_per_satellite_year", "Per satellite / year", { help: "Operations of each satellite" })
];

// --- Values ---

// Parses a duration (seconds, or an ISO 8601 duration such as "PT1H30M").
function parseDuration(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  if (typeof value === "number") {
    return value;
  }
  const match = /^(-)?P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$/.exec(value);
  if (!match) {
    return Number(value);
  }
  const seconds = 86400 * Number(match[2] || 0) + 3600 * Number(match[3] || 0)
    + 60 * Number(match[4] || 0) + Number(match[5] || 0);
  return match[1] ? -seconds : seconds;
}

// Parses a list of numbers separated by commas or spaces.
function parseNumbers(text) {
  return _.map(_.filter(String(text).split(/[\s,;]+/), Boolean), function(part) {
    const number = Number(part);
    if (!isFinite(number)) {
      throw new Error("Not a number: " + part);
    }
    return number;
  });
}

// Parses points, each a line of its latitude, longitude, and (optional)
// elevation.
function parsePoints(text) {
  const lines = _.filter(_.map(String(text).split(/\r?\n/), _.trim), Boolean);
  return _.map(lines, function(line) {
    const numbers = parseNumbers(line);
    if (numbers.length < 2 || numbers.length > 3) {
      throw new Error("Not a latitude and longitude: " + line);
    }
    if (Math.abs(numbers[0]) > 90 || Math.abs(numbers[1]) > 180) {
      throw new Error("Latitudes are from -90 to 90 degrees, and longitudes from -180 to 180: " + line);
    }
    return _.zipObject(_.take(["latitude", "longitude", "elevation"], numbers.length), numbers);
  });
}

function resolveDefault(field) {
  return _.isFunction(field.default) ? field.default() : _.cloneDeep(field.default);
}

// Creates an object of a type with default values.
export function createDefault(spec, type) {
  const object = type === undefined ? {} : { type: type };
  _.forEach(spec.fields, function(field) {
    if (field.key && field.default !== undefined) {
      _.set(object, field.key, resolveDefault(field));
    }
  });
  return object;
}

// Converts a schema (SI) value to a form value.
function toFormValue(field, value) {
  if (value === null || value === undefined) {
    return "";
  }
  const scale = field.scale || 1;
  switch (field.type) {
    case "number":
    case "integer":
      return Number((value / scale).toPrecision(12));
    case "duration":
      return Number((parseDuration(value) / scale).toPrecision(12));
    case "numbers":
    case "durations":
      return _.map(_.castArray(value), function(duration) {
        return Number((parseDuration(duration) / scale).toPrecision(12));
      }).join(", ");
    case "points":
      return _.map(value, function(point) {
        return _.compact([String(point.latitude), String(point.longitude), point.elevation ? String(point.elevation) : ""]).join(", ");
      }).join("\n");
    case "datetime":
      return toDateTimeInput(value);
    case "time":
      return String(value).substring(0, 8);
    case "tle":
      return _.isArray(value) ? value.join("\n") : String(value);
    case "omm":
      return elementsToOmm(value);
    default:
      return value;
  }
}

// Converts a form value to a schema (SI) value (`undefined` for blank),
// throwing an error if the value cannot be converted.
function fromFormValue(field, value) {
  const scale = field.scale || 1;
  switch (field.type) {
    case "number":
    case "integer":
    case "duration":
      if (value === "" || value === null) {
        return undefined;
      }
      return field.type == "integer" ? Math.round(Number(value)) : Number(value) * scale;
    case "numbers":
    case "durations": {
      const numbers = parseNumbers(value);
      if (numbers.length == 0) {
        throw new Error("Enter at least one number.");
      }
      return _.map(numbers, function(number) { return number * scale; });
    }
    case "points":
      return parsePoints(value);
    case "datetime":
      return value ? fromDateTimeInput(value).toISOString() : undefined;
    case "time":
      return value ? (value.length == 5 ? value + ":00" : value) : undefined;
    case "tle":
      return _.filter(_.map(String(value).split(/\r?\n/), _.trim), function(line) { return line.length > 0; });
    case "omm":
      return ommToElements(value);
    default:
      return value;
  }
}

// --- Rendering ---

// Renders form fields for an object into a container, in rows of a number of
// columns (by default, two). Text fields and elements span a row, date-times
// two columns of rows of four or more (they need about twice the width of a
// number), and other fields one column, unless they set `span` (a number of
// columns). Consecutive fields of a `group` (such as a minimum and maximum)
// share a row: a group that does not fit in the rest of a row starts the next.
// Calls `onChange(key)` after each change is written to the object.
// An aircraft that flies through waypoints, and a weather radar, of matchup
// analyses (`design.platforms`).
export const AIRCRAFT_FIELDS = [
  { key: "name", label: "Name", type: "text", default: "Aircraft" },
  { key: "waypoints", label: "Waypoints (latitude, longitude; one a line)", type: "points", default: [
    { latitude: 34.63, longitude: -118.08 }, { latitude: 36.61, longitude: -97.49 }
  ] },
  { key: "start", label: "Takeoff, after the start of the analysis", type: "number", unit: "h", min: 0, step: "any", default: 12 },
  { key: "ground_speed", label: "Ground speed", type: "number", unit: "km/h", scale: 1 / 3.6, min: 0, step: "any", default: 200 },
  { key: "altitude", label: "Altitude", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 20000 },
  { key: "swath_width", label: "Swath width", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 10000, help: "Width of the ground it measures along its path: it passes the sites within half of it" },
  { type: "note", label: "Flies the shortest path between waypoints at a constant speed." }
];
export const RADAR_FIELDS = [
  { key: "name", label: "Name", type: "text", default: "Radar" },
  _.assign({ key: "latitude", label: "Latitude", type: "number", min: -90, max: 90, default: 33.29 }, ANGLE),
  _.assign({ key: "longitude", label: "Longitude", type: "number", min: -180, max: 180, default: -111.67 }, ANGLE),
  { key: "elevation", label: "Ground elevation (above the ellipsoid)", type: "number", unit: "m", step: "any", default: 0 },
  { key: "height", label: "Height of the antenna", type: "number", unit: "m", min: 0, step: "any", default: 20 },
  { key: "max_range", label: "Max. range", type: "number", unit: "km", scale: 1000, min: 0, step: "any", default: 460e3 },
  _.assign({ key: "beam_width", label: "Beam width", type: "number", min: 0, max: 180, default: 0.95 }, ANGLE),
  _.assign({ key: "min_elevation_angle", label: "Lowest beam", type: "number", min: -90, max: 90, default: 0.5, help: "Elevation angle of the lowest beam scanned" }, ANGLE),
  _.assign({ key: "max_elevation_angle", label: "Highest beam", type: "number", min: 0, max: 90, default: 19.5, help: "Elevation angle of the highest beam scanned" }, ANGLE),
  { type: "note", label: "By default, as the weather radars of the United States (NEXRAD)." }
];

export function createAircraft(name) {
  return _.assign(createDefault({ fields: AIRCRAFT_FIELDS }, "aircraft"), { name: name });
}

export function createRadar(name) {
  return _.assign(createDefault({ fields: RADAR_FIELDS }, "radar"), { name: name });
}

export function renderFields(container, fields, object, onChange, columns) {
  columns = columns || 2;
  function spanOf(field) {
    const wide = _.includes(["tle", "omm", "text", "points", "numbers", "durations", "choices"], field.type);
    return Math.min(field.span || (wide ? columns : field.type == "datetime" && columns >= 4 ? 2 : 1), columns);
  }
  const shown = _.filter(fields, function(field) {
    return !field.showIf || field.showIf(object);
  });
  container.empty();
  let row = null;
  let count = 0;
  _.forEach(shown, function(field, i) {
    if (field.type == "note") {
      container.append($("<p>").addClass("small text-muted").text(field.label));
      return;
    }
    const id = "field-" + _.uniqueId();
    const span = spanOf(field);
    // the span of the group the field starts (if any)
    let groupSpan = span;
    if (field.group && (i == 0 || shown[i - 1].group != field.group)) {
      groupSpan = _.sumBy(_.takeWhile(shown.slice(i), { group: field.group }), spanOf);
    }
    if (!row || count + Math.min(groupSpan, columns) > columns) {
      row = $("<div>").addClass("form-row");
      container.append(row);
      count = 0;
    }
    const group = $("<div>").addClass("form-group mb-2").addClass("col-sm-" + 12 / columns * span);
    const label = $("<label>").attr("for", id).addClass("small mb-0").text(field.label);
    if (field.help) {
      label.attr("title", field.help).append(" ", $("<i>").addClass("far fa-question-circle text-muted"));
    }
    let input;
    const value = field.get ? field.get(object) : _.get(object, field.key);
    if (field.type == "select") {
      input = $("<select>").addClass("form-control form-control-sm");
      _.forEach(field.options, function(option) {
        input.append($("<option>").val(JSON.stringify(option.value)).text(option.label));
      });
      // (a property left out has its default)
      input.val(JSON.stringify(value !== undefined ? value : field.default !== undefined ? resolveDefault(field) : null));
      input.on("change", function() {
        const selected = JSON.parse(input.val());
        if (field.set) {
          field.set(object, selected);
        } else {
          _.set(object, field.key, selected);
        }
        onChange(field.key);
      });
    } else if (field.type == "choices") {
      const list = $("<div>").attr({ id: id, role: "group", "aria-label": field.label });
      _.forEach(field.options, function(option, k) {
        list.append($("<div>").addClass("form-check form-check-inline").append(
          $("<input type='checkbox'>").addClass("form-check-input").attr("id", id + "-" + k).val(option.value)
            .prop("checked", _.includes(value, option.value)),
          $("<label>").addClass("form-check-label").attr("for", id + "-" + k).text(option.label)
        ));
      });
      list.on("change", "input", function() {
        // (any others, set in JSON, are kept)
        const listed = _.map(field.options, "value");
        const checked = list.find("input:checked").map(function() { return $(this).val(); }).get();
        const chosen = checked.concat(_.difference(field.get ? field.get(object) : _.get(object, field.key), listed));
        if (field.set) {
          field.set(object, chosen);
        } else {
          _.set(object, field.key, chosen);
        }
        onChange(field.key);
      });
      row.append(group.append(label.removeAttr("for"), list));
      count += span;
      return;
    } else if (field.type == "checkbox") {
      input = $("<input type='checkbox'>").addClass("form-check-input");
      input.prop("checked", !!value);
      input.on("change", function() {
        _.set(object, field.key, input.is(":checked"));
        onChange(field.key);
      });
      group.addClass("pt-3");
      group.append($("<div>").addClass("form-check").append(input.attr("id", id), label.addClass("form-check-label")));
      row.append(group);
      count += span;
      return;
    } else if (_.includes(["tle", "omm", "points"], field.type)) {
      input = $("<textarea spellcheck='false'>").attr("rows", { tle: 2, omm: 12, points: 4 }[field.type])
        .addClass("form-control form-control-sm mono");
      input.val(toFormValue(field, value));
    } else {
      const types = { number: "number", integer: "number", duration: "number", datetime: "datetime-local", time: "time", text: "text" };
      input = $("<input>").attr("type", types[field.type] || "text").addClass("form-control form-control-sm");
      if (field.type == "integer") {
        input.attr("step", 1);
      } else if (field.step !== undefined) {
        input.attr("step", field.step);
      }
      if (field.type == "datetime" || field.type == "time") {
        input.attr("step", 1);
      }
      if (field.min !== undefined) { input.attr("min", field.min); }
      if (field.max !== undefined) { input.attr("max", field.max); }
      if (field.optional) { input.attr("placeholder", field.placeholder || "(default)"); }
      input.val(toFormValue(field, value));
    }
    // an error converting the value is shown (keeping the input) until fixed
    const feedback = $("<div>").addClass("invalid-feedback");
    if (field.type != "select") {
      input.on("change", function() {
        let converted;
        try {
          converted = fromFormValue(field, input.val());
          if (field.set && (converted !== undefined || field.optional)) {
            field.set(object, converted);
          }
        } catch (e) {
          input.addClass("is-invalid");
          feedback.text(e.message).show();
          return;
        }
        input.removeClass("is-invalid");
        feedback.hide();
        if (converted === undefined) {
          if (field.optional) {
            if (!field.set) {
              _.unset(object, field.key);
            }
          } else {
            input.val(toFormValue(field, field.get ? field.get(object) : _.get(object, field.key)));
            return;
          }
        } else if (!field.set) {
          _.set(object, field.key, converted);
        }
        onChange(field.key);
      });
    }
    input.attr("id", id);
    if (field.unit) {
      group.append(label, $("<div>").addClass("input-group input-group-sm").append(
        input,
        $("<div>").addClass("input-group-append").append($("<span>").addClass("input-group-text").text(field.unit))
      ));
    } else {
      group.append(label, input);
    }
    group.append(feedback);
    row.append(group);
    count += span;
  });
}

// Keys of an object type (to remove when the type changes).
export function specKeys(spec) {
  return _.uniq(_.compact(_.map(spec.fields, function(field) {
    return field.key ? field.key.split(".")[0] : null;
  })));
}

// Changes the type of an object in place, removing the properties of the
// former type and adding defaults of the new type, while keeping shared
// properties (such as `name`) and properties edited in JSON.
export function changeType(object, specs, type) {
  const former = specs[object.type || "satellite"];
  const next = specs[type];
  const keep = specKeys(next);
  if (former) {
    _.forEach(specKeys(former), function(key) {
      if (!_.includes(keep, key)) {
        delete object[key];
      }
    });
  }
  const defaults = createDefault(next, type);
  _.forEach(defaults, function(value, key) {
    if (object[key] === undefined || key == "type") {
      object[key] = value;
    }
  });
  return object;
}

// Changes the type of the attitude of a system in place (null for none, so
// that its body is aligned with nadir), keeping the settings that both types
// have. The attitude sets the direction in which the body flies forward, which
// instruments then cannot set: it takes that of the instruments, if any.
export function changeAttitudeType(system, type) {
  const former = system.attitude;
  if (!type) {
    delete system.attitude;
    return;
  }
  const spec = specOf(ATTITUDE_SPECS, type);
  const attitude = createDefault(spec, type);
  if (former) {
    _.assign(attitude, _.pick(former, ["velocity_frame", "yaw_angle"]));
  } else {
    const frame = _.find(_.map(system.instruments, "velocity_frame"), Boolean);
    if (frame) {
      attitude.velocity_frame = frame;
    }
  }
  _.forEach(system.instruments, function(instrument) {
    delete instrument.velocity_frame;
  });
  system.attitude = attitude;
}

// Creates an instrument of a type, keeping the name and shared settings.
export function changeInstrumentType(instrument, type) {
  const spec = specOf(INSTRUMENT_SPECS, type);
  const next = createDefault(spec, type);
  next.name = instrument.name || "Default";
  _.forEach(specKeys(spec), function(key) {
    if (instrument[key] !== undefined && _.includes(specKeys({ fields: COMMON_INSTRUMENT_FIELDS }), key)) {
      next[key] = instrument[key];
    }
  });
  return next;
}

export function createInstrument(name) {
  return _.assign({ name: name || "Default" }, createDefault(INSTRUMENT_SPECS.instrument, "instrument"));
}

export function createSatellite(name) {
  return {
    type: "satellite",
    name: name || "New Satellite",
    orbit: createDefault(ORBIT_SPECS.circular, "circular"),
    instruments: [createInstrument()]
  };
}

export function createStation(name) {
  return _.assign(createDefault({ fields: STATION_FIELDS }), { name: name || "Station" });
}
