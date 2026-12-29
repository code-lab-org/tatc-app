# Changelog

All notable changes to the TAT-C web application are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). The version is set
by `__version__` in `src/tatc_app/__init__.py`.

## [Unreleased]

### Added

- Tasking and matchup analyses optionally measure the value of each member of the
  design (`memberValue` of their requests), as other analyses do: how the requests
  imaged and delivered, or the sites, radars, and flights matched, change without
  each satellite (or constellation) and, for tasking, each ground station. Each
  schedule without a member counts toward `TATC_MAX_TASKING_LOAD`.

### Fixed

- Tasking analyses through ground stations no longer fail if a satellite has no
  contact with any of them: it receives no requests, so it takes no images.

### Changed

- Latency analyses that measure the value of each member from data volumes analyze
  the flow of data without each member once in each worker process, rather than for
  every chunk of points. Each flow without a member counts toward
  `TATC_MAX_FLOW_SAMPLES`, so long analyses of many satellites may need a longer
  time step, or to measure the value of whole constellations.
- Coverage, coincidence, sounding, and sweep analyses measure the value of members
  (or the coverage of designs) up to five times faster, with the same results.
- The server and workers exchange points, observations, and other data frames in a
  compact form rather than as GeoJSON, which takes a fraction of the time and size.
  Results are the same. Update the server and workers together.
- The Docker images and CI install the versions of dependencies in `constraints.txt`,
  so rebuilding a release installs the same ones.
- Each type of analysis of the web app is in a module of its own
  (`static/analyses`), with its inputs, display modes, data, and comparison of runs,
  and no modules import each other in a cycle.
- CI checks the Python code with pylint and the JavaScript code with ESLint.
- Browser tests run on four machines in CI, each with a quarter of the tests
  (`TATC_BROWSER_SHARD`, such as `1/4`), and those marked `no_globe`, such as tests
  of forms, do not draw the globe.

## [2.3.0] - 2026-12-28

### Added

- Matchups (`/analyze/matchups`, and Surface, Radar, and Air Matchups on the
  Analysis tab): when satellites observe the same places as surface stations,
  weather radars, and aircraft, to validate or complement their data. Stations and
  radars are those of the 14 networks of the system catalog (such as ASOS, NEON,
  USGS streamgages, and NEXRAD), optionally within a region, the target points of
  the design, and radars added to it. Aircraft fly through waypoints, and match
  satellites that observe their path within a time difference. Results have the
  matchups of each network, station, radar, flight, and satellite, the share of the
  coverage of radars observed, and the sites and radars that flights pass.
  - `GET /catalog/surface-networks` lists the networks.
  - Aircraft and radars are saved with the design.
  - An analysis has up to `TATC_MAX_MATCHUP_SITES` sites (2,000 by default), and up
    to `TATC_MAX_MATCHUP_RADAR_LOAD` radars times satellites times days (5,000 by
    default). Update the server and workers together.
- Tasking of agile satellites (`/analyze/tasking`, and Tasking of Agile Satellites
  on the Analysis tab): the schedule of images of requested targets by satellites
  that turn to point at one at a time, given how quickly they turn. Requests are
  target points, each with any name, priority, and window of time, or every point
  of a region's grid. Results have the share of requests imaged, why others are not
  (out of reach, or for lack of time), waits, and a chart of the schedule, and the
  map shows each request as it is imaged.
  - Satellites optionally receive requests and deliver images only at contacts with
    ground stations.
  - Target points can be edited, and added as a list.
  - An analysis has up to `TATC_MAX_TASKING_REQUESTS` requests (1,000 by default),
    and up to `TATC_MAX_TASKING_LOAD` requests times satellites times days (100,000
    by default). Update the server and workers together.
- Analyses of soundings (`/analyze/soundings`, and Soundings on the Analysis
  tab): the radio occultations, limb scans, and reflections of navigation signals
  that satellites collect, their number, latitudes, and local times of day, and
  how they cover a grid of points, each sounding observing the points within a
  radius. The map shows each sounding as it is made. Results have the statistics
  of coverage, with any sampling sufficiency, event response, and value of each
  satellite.
  - Limb, radio occultation, and GNSS reflectometry instruments have forms, and
    are listed in the instrument catalog and carried by satellites of the system
    catalog (such as COSMIC-2, CYGNSS, Aura, and Metop). Other analyses skip them,
    and refuse a satellite with no other instrument (HTTP 422).
  - An analysis has up to `TATC_MAX_SOUNDINGS` soundings (250,000 by default) and
    `TATC_MAX_SOUNDING_OBSERVATIONS` observations of points by them (2 million by
    default), as estimated. Update the server and workers together.
- Design sweeps (`/analyze/sweep`, and Design Sweep on the Analysis tab): the
  coverage of a region, and any event response, of every combination of values of
  up to four parameters of a design (listed, or as a range such as `400:800:50`),
  with the size of the spacecraft that vary and, from the costs given, the cost of
  their development, production, launch, and operations. The results compare the
  designs by two metrics, mark those that no other beats, and set the design to one
  chosen. A saved sweep keeps all of its designs.
  - A sweep counts as one running analysis, of up to `TATC_MAX_SWEEP_DESIGNS`
    designs (200 by default) and `TATC_MAX_SWEEP_POINTS` points over all designs
    (100,000 by default). Update the server and workers together.
- Spacecraft sizing of a design (`POST /size/spacecraft`, and Sizing on the
  Design tab): the propellant, launch mass, velocity budget, and orbit lifetime
  of each satellite, with its solar arrays and battery if assumed, and whether
  its orbit lasts its life and decays in time after it. A new tab of the
  satellite dialog sets what is known of a spacecraft (its masses, power, design
  life, drag area, and propulsion), and instruments have a mass and power. The
  assumptions common to all satellites are saved with the design.
- Data volumes of latency analyses (`dataFlow` of their requests): latency given
  the data that satellites generate and store, the rates of their links, and the
  antennas of ground stations and relays, rather than the timing of contacts
  alone. Results give the data generated, delivered, lost, and stored by each
  satellite and over time, the data through each station and relay and how busy
  its antennas are, and the links taken, which the map animates. The value of
  each member includes the data delivered.
  - A new tab of the satellite dialog sets the data rate, storage, and downlink
    rate of satellites, and stations and relays have a number of antennas.
  - Satellites, ground stations, and relays loaded from the TAT-C system catalog
    have their cataloged storage, transmitters, and antennas, if published.
  - An analysis has up to `TATC_MAX_FLOW_SAMPLES` time steps over all satellites
    (3 million by default).
- Value of each member of a design, of coverage, coincidence, and latency
  analyses (`memberValue` of their requests): how the share of the region
  observed (or downlinked), the mean revisit (or latency), and any event
  response change without each satellite, or each satellite or constellation,
  and without each ground station and relay, for up to
  `TATC_MAX_VALUED_MEMBERS` members (100 by default).
- Latency analyses downlink observations through relays and crosslinks, and
  include processing times:
  - Relays (`relays` of requests) of geostationary satellites, such as NASA's
    Tracking and Data Relay Satellites, which `GET /catalog/relays` gives.
    An analysis needs a ground station or a relay.
  - Crosslinks (`crosslinks`) between the satellites of the design, which
    forward data to the satellite that can downlink them first, for up to
    `TATC_MAX_LINKED_SATELLITES` satellites (100 by default).
  - The time to process data onboard before they are sent
    (`onboardProcessing`), and on the ground (`processing`), which counts
    toward the latency and event response.
  - Results give the contacts with each relay, the share of observations
    downlinked through relays and crosslinks, and the timelines of both, which
    the map animates.
- Forms for more of TAT-C's designs of satellites and constellations:
  - Precessing orbits, whose local time of day drifts through the day over a
    period.
  - Common-ground-track constellations, whose satellites trail an orbit along its
    ground track by a list of delays (also new in requests).
  - Walker constellations whose satellites do not divide evenly among planes: fill
    each plane in turn (as before), or spread them over every plane.
  - Streets-of-coverage constellations sized by a minimum elevation angle.
  - Attitudes: fixed angles, pointing at targets, or following the sun glint, on a
    new tab of the satellite dialog. (Schedules of attitudes and angle profiles
    are edited in the JSON tab.)
- Every country of the bundled map is listed as a region (`GET
  /generate/countries`), and a region with no points at the distance of its grid
  says so.
- Saved runs keep the version of TAT-C that gave their results
  (`tatc_version`, also of analysis results), and comparing runs warns if
  their versions differ or were not recorded (as for runs saved before).
- Ground station catalog: the Latency analysis adds stations of the ground
  networks of the TAT-C system catalog (NASA's Near Earth Network, NOAA's
  stations, and those of commercial services), which `GET /catalog/networks`
  lists. Stations have a ground elevation.
- Latency results give the contacts with each ground station (`stations` of
  their summary): their number, total and mean duration, and the longest and
  mean time between them.
- Event response time of coverage, coincidence, and latency analyses
  (`eventResponse` of their requests): the time from an event, equally likely
  to begin at any time of the analysis period, to the next observation (or
  coincidence) of its place, or to the delivery of an observation. Results give
  the mean, median, 90th percentile, and longest response, the share of events
  answered, and, with a deadline, the share answered within it, for each point
  and over the region.
- `GITHUB_ORGS`: the GitHub organizations whose members can sign in with GitHub
  (anyone with a GitHub account, if not set). Sign in with GitHub is offered only
  if `GITHUB_CLIENT_ID` is set.
- The documentation is built on pull requests and published to GitHub Pages
  on each push to `main`.

### Changed

- Saved runs migrate to version 3 of the database schema on first use, with no
  version of TAT-C for existing runs.
- The Information tab shows the version of TAT-C installed on the server, also
  the `x-tatc-version` of the OpenAPI schema, rather than a fixed one.
- New pointed instruments are swept along track (Swept along track, in the form
  of an instrument): their footprints cover the whole of each time step, so that
  ground track swaths have no gaps. Their along-track field of view, of 1 degree
  by default, left most of the swath out. Instruments of saved designs do not
  change: check Swept along track for them to have no gaps.
- Ground track swaths of conical instruments have no gaps between time steps,
  also those of saved designs: the arc that they scan sweeps over the whole of
  each step, rather than only the width of their along-track field of view.
- Require TAT-C 3.12 (>= 3.12.0, < 3.13). Update workers with the server.
  Some results change, so runs saved before differ from new ones:
  - The points of Fibonacci lattices, and of the last row and column of
    equally spaced grids, move slightly.
  - Equally spaced cells cover the whole region, including those whose centers
    are outside its bounds, which were left out.
  - Instruments with fields of regard wider than 180 degrees observe to the
    horizon, rather than less the wider they are.
- The system catalog adds CYGNSS.
- Regions follow their edges as drawn, straight in longitude and latitude,
  including swath regions with edges longer than 180 degrees of longitude. In
  requests, a region across the antimeridian has longitudes beyond 180 degrees
  (such as 170 to 190).
- ID tokens are validated with `joserfc` (now a direct dependency), as
  `authlib.jose` is deprecated.
- Only published releases are deployed, not each push to `main`: the server
  checks out the latest release, and the `latest` images are those of the
  latest release (each push to `main` still pushes images tagged with its
  commit SHA, and each release, images tagged with its version).

### Fixed

- Double clicking a satellite, ground station, or relay of a list opens it.
- Regions that reach the South Pole, such as the globe, no longer stop the map
  from rendering.
- Results are animated when a wide footprint barely crosses the antimeridian,
  which failed (HTTP 500).
- The database of saved designs and runs opens again after an earlier release
  of the server has opened it.
- Regions across the antimeridian: a longitude minimum greater than the maximum
  (such as 170 to -170) gives the region across it, and custom regions follow
  the polygon drawn on the globe. Their grids went the long way around.
- The schema reference documents the changes to a saved run (`RunUpdate`),
  and the README's link to the changelog works in the documentation.
- Timelines of analysis results no longer use pandas behavior deprecated in
  pandas 3.1 (categoricals of unknown values, and `Series.values` of
  timezone-aware times).

## [2.2.1] - 2026-11-27

### Fixed

- The animation of satellites and their footprints shows after running an
  analysis: it loaded hidden, as the analysis layer stayed hidden from
  before there were results to show.

## [2.2.0] - 2026-11-27

### Added

- `TATC_GENERATION_TIMEOUT`: time that a request waits for a worker to
  generate its points or cells before failing (HTTP 503), 300 seconds by
  default.
- `TATC_MAX_TRACK_POSITIONS`: maximum number of positions (member satellites
  times sample times) of an orbit or ground track request, 200,000 by
  default (HTTP 422 beyond it).
- Prompt to sign in again when a session expires, rather than show each
  request's error.

### Changed

- Workers generate points and cells from their own queue (`generation`), so
  a request waits for the next free worker process rather than behind queued
  analyses. Workers started without `-Q` consume both queues; update workers
  with (or before) the server.
- The frontend is part of the package (`src/tatc_app/static`), so the server
  no longer depends on starting from the project root.
- Listing saved designs and runs no longer reads their data and inputs.
- Simplify the backend: analyses share their result endpoints, the CZML
  builders are split into modules, swath summaries are in the swaths
  package, and the `.env` file is loaded once. The API and the results of
  analyses are unchanged.
- Orbit and ground track requests count toward `TATC_MAX_ACTIVE_ANALYSES`
  (HTTP 429 beyond it), and are analyzed in tasks of about 1,000 positions
  (several member satellites each, if they have few times) rather than one
  task for every 100 times of each member.
- The tasks that combine coverage and latency analyses and that collect
  tracks take new arguments: update workers with the server.
- Declare the libraries the app imports (geopandas, numpy, pandas, pyproj,
  and shapely), require authlib < 2, and drop unused aiofiles and tzlocal.
- Analyses are polled less often as they run (every second at first, up to
  every 4 seconds), and polls that fail with network or server errors are
  retried rather than ending the analysis.
- Simplify the frontend: each analysis type's inputs and data are in one
  place (`analysis-types.js`), and requests, number formatting, and summary
  charts share their helpers.
- The DataTables stylesheet and scripts are checked against integrity
  hashes, as every other CDN asset is.
- The frontend is ES modules, loaded from `main.js`, rather than scripts
  sharing global names in the order of `index.html`: each module imports
  what it uses, and `main.js` sets the modules up in order.
- CI runs the tests in a process per CPU and reports the code they cover
  (`pytest -n auto --cov=tatc_app`, with `pytest-xdist` and `pytest-cov` in
  the `dev` dependencies). Tests check that every endpoint requires a signed-in
  user, that every analysis counts toward `TATC_MAX_ACTIVE_ANALYSES`, and the
  progress and failure of tasks.
- Browser tests wait for the app's requests and dialogs rather than for fixed
  times or for the network to be idle (as the globe loads imagery), and run a
  server for each test process rather than each module, so that they may run
  in parallel (`pytest tests/browser -n 4`): about 120 s rather than 200 s in
  one process, and 55 to 65 s in 4, with CPUs to spare. CI runs them in one
  process, as its few CPUs are busy with one, and logs the time of each test
  (`--durations=0`).
- Browser tests have animation frames every 500 ms rather than 60 times a
  second, as without a GPU (as in CI) Cesium draws each frame of the globe in
  software, at seconds of CPU per frame: with software rendering, the tests
  take about 140 s rather than 570 s.
- Workers store analysis results as the endpoints respond with them, so the
  endpoints return them as stored rather than parse, validate, and serialize
  them again; and responses are gzipped at level 4 rather than 9 (4 to 5
  times faster, for responses 4 to 5% larger). A 3.3 MB coverage result is
  retrieved in about 50 ms rather than 240 ms. Update workers with the
  server.
- Workers store results gzipped (about a fifth of their size in Redis), which
  requires Celery >= 5.7, and each worker process reserves one task at a time
  rather than four, so tasks (and generation requests) don't wait behind a
  busy process while others are idle.
- The tasks that collect member tracks to animate an analysis receive its
  display period and step rather than every display time (up to 20,000 for
  each member). Update workers with the server.
- Gridding statistics of points to cells is vectorized: 0.1 s rather than
  1.4 s for 100,000 cells (means may differ in their last digit).
- Swath coverage curves of a region compute the area observed only at the
  times that observe more of it (for example, 43 ms rather than 376 ms for a
  region observed at 18 of the curve's 201 times).
- Deploy only after the images of a push to `main` are built (once its tests
  pass), rather than also as soon as it is pushed: a push that fails its tests
  no longer deploys its compose and config files with the previous images.

### Fixed

- Polling task status and progress no longer blocks other requests to the
  server.
- Result layers that finish loading after being replaced or cleared no longer
  stay on the globe, and layers hidden while loading stay hidden.
- Dialogs are labelled by their titles for screen readers, and close with
  Escape as soon as they show.
- Respond with MessagePack to requests with `Accept: application/x-msgpack`,
  as documented, rather than JSON (msgpack-asgi 2 changed its default type to
  `application/vnd.msgpack`).

## [2.1.0] - 2026-11-25

### Added

- Save analysis runs under saved designs: runs save under the saved design
  last opened or saved, list grouped by design, and move between designs.
  Saved designs count their runs. `GET /runs` filters runs by design, and
  `PATCH /runs/{id}` changes the design of a run.
- Compare the current analysis results with saved runs without saving them
  first, from the Analysis tab (Compare runs) or the Results dialog.
- Ground track swaths over a region, with the coverage of the region, and an
  animation duration (#17).
- Ground sample sizes of observations (#16).
- Coincident observations analysis (#14).
- Sampling sufficiency of coverage analyses (#15).
- Save designs and analysis runs to users' accounts, and compare saved runs
  (#13).
- Summaries of coverage and latency results over the region (#13).
- Limits on the work each request may enqueue (#13).
- CI tests before building images (#13).
- Display panel of view options and legends, and a dark theme (#12).
- Orbits from orbit mean-elements messages (OMM) as well as TLE (#12).
- API documentation (#11).
- Prompt users to sign in when they arrive (#10).

### Changed

- Require TAT-C 3.8 (>= 3.8.0, < 3.9), whose system catalog adds relaying
  systems (TDRS) and systems in storage (#18).
- Saved runs migrate to version 2 of the database schema on first use, with
  existing runs under no design.
- Deleting a saved design deletes the runs saved under it.
- Browsers revalidate frontend files before each use (#12).
- Refactor the backend around a shared analysis package, and the frontend
  (#11).

### Fixed

- Large and high-altitude footprints in Cesium (#12).
- The analysis animation is limited to the analysis duration (#12).
- Editing, analysis, and animation bugs (#11).

## [2.0.0] - 2026-11-23

### Added

- Authenticate users with Dex (OpenID Connect).
- Load satellites from the TAT-C system catalog with CelesTrak elements, and
  add instruments from the TAT-C instrument catalog.
- Expanded, animated analyses, with per-instrument footprints, colors, and
  filters.
- Editor panel embedded in the Cesium view as a collapsible drawer.

### Changed

- Require TAT-C 3.7.0.
- Cancel analysis runs when the analysis type changes, and drop results that
  include a removed satellite.

### Fixed

- Footprints and swaths that cover a pole, and footprints of non-simple
  instruments in animations.
- Overflight analysis of points with no observations.
- CelesTrak elements of large catalog numbers.

## [1.1.0] - 2026-09-04

### Added

- Automatic deployment with images from the GitHub Container Registry.
- Error handling and logging of failed Celery tasks.

### Changed

- Require TAT-C 3.5.0, with adapters to its interface and orbit schemas.
- Split development and production Docker Compose files.

## [1.0] - 2024-07-31

### Added

- Web application extracted from TAT-C into its own package.

[Unreleased]: https://github.com/code-lab-org/tatc-app/compare/v2.3.0...HEAD
[2.3.0]: https://github.com/code-lab-org/tatc-app/compare/v2.2.1...v2.3.0
[2.2.1]: https://github.com/code-lab-org/tatc-app/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/code-lab-org/tatc-app/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/code-lab-org/tatc-app/compare/ae1ad0e...v2.1.0
[2.0.0]: https://github.com/code-lab-org/tatc-app/commit/ae1ad0e
[1.1.0]: https://github.com/code-lab-org/tatc-app/commit/40868a2
[1.0]: https://github.com/code-lab-org/tatc-app/commit/e1e4b4e
