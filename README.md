# TAT-C Web Application

The web application is built on top of [TAT-C](https://github.com/code-lab-org/tatc) to expose
analysis functions as RESTful web services, distribute computational load over
multiple worker machines using a parallel task-worker architecture (Celery),
and provide a browser-based graphical user interface (GUI) with geospatial
visualization (Cesium) that allows users to run and visualize results for a
subset of TAT-C analysis functions without requiring Python knowledge.

The TAT-C web application contains four major components:
 * Server: hosts the TAT-C application programming interface (API) and graphical user interface (GUI)
 * Worker: executes low-level tasks
 * Broker: coordinates the list of tasks between server and worker(s)
 * Backend: stores completed task outputs

The web application is configured to support the RabbitMQ Broker and Redis Backend.

The application requires TAT-C version 3.12 and accepts all of its space-domain
platforms: satellites and Walker, train, common-ground-track, MOG, and
streets-of-coverage (SOC) constellations, with every orbit type (including two
line elements, and repeat ground track and precessing orbits), instrument type
(simple, pointed, and conical, and limb, radio occultation, and GNSS reflectometry
sounders), and attitude (fixed angles, pointing at targets
or the sun glint, and schedules of them). It supports the following analyses, each split into parallel worker
tasks and visualized with animated results (CZML) in the GUI:
 * Coverage and revisit (`/analyze/coverage`): observations of a grid of points and cells,
   optionally with their sampling sufficiency: the error of estimating the mean of a field
   over the period from each point's samples (for a field with a decorrelation time), and
   how the samples spread in time and local time of day; and the ground sample size of
   each observation (for instruments with pixels), optionally counting only observations
   at most a maximum size.
 * Coincident observations (`/analyze/coincidence`): periods when several satellites (or
   satellites and constellations) observe a point of the grid at once, within a time
   difference, as for cross-calibration matchups, with the statistics of coverage of those
   periods (and optionally their sampling sufficiency).
 * Soundings (`/analyze/soundings`): the radio occultations, limb scans, and reflections
   of navigation signals that sounders collect, where and at what local times they are, and
   how they cover a grid of points, each sounding observing the points within a radius.
 * Ground track swaths (`/analyze/swaths`): instrument swaths that accumulate over the
   animation; optionally clipped to a region, with the share of its area observed over the
   analysis period, its observations and revisit, and optionally coincident swaths: the areas
   two satellites observe in common within a time difference.
 * Data latency (`/analyze/latency`): latency to downlink observations at ground stations,
   directly or through relay satellites and crosslinks between satellites, with any time to
   process data onboard and on the ground, and the contacts with each station and relay.
   Optionally from the volumes of data satellites generate, store, and send at the rates of
   their links, as they wait for free antennas and lose data while their storage is full.
 * Tasking (`/analyze/tasking`): the schedule of images of requested targets (or of every
   point of a region's grid) by agile satellites that turn to point at one at a time, with
   the requests left out and why, and how long requests wait for their images, optionally
   with requests and images sent through ground stations.
 * Matchups (`/analyze/matchups`): when satellites observe the same places as surface
   stations, weather radars, and aircraft, to validate or complement their data.
 * Point access (`/analyze/overflight`): access windows of satellites to target points.
 * Design sweeps (`/analyze/sweep`): the coverage of a region, spacecraft sizes, and cost of
   every combination of values of parameters of a design, to find those that trade off best.

Coverage, coincidence, sounding, and latency analyses, and design sweeps, optionally
assess event response: the time from an event, equally likely to begin at any time of the analysis
period, to the next observation (or coincidence, or sounding) of its place, or to the
delivery of an observation, and the share of events answered by a deadline.

These analyses (other than sweeps), tasking, and matchups also optionally measure the
value of each member of the design: how their results change without each satellite (or
constellation) and, for latency and tasking, without each ground station (and, for
latency, each relay).

Sounders have no view of targets, so only analyses of soundings use them: others
skip the sounders of a satellite, and refuse one with nothing else. The navigation
satellites whose signals they receive are those of the TAT-C catalog, in idealized
orbits, so the number and pattern of occultations and reflections are
representative, but not each one.

Coverage and latency results also summarize the region: the share of it
observed (or downlinked), distributions of revisit (or latency) times, and the
share observed over time, weighting points by the area each represents.

Spacecraft sizing (`POST /size/spacecraft`) is a first check that the
satellites of a design are feasible: the propellant to hold their orbits against
drag and leave them after their life, their launch mass, solar arrays, and
battery, and how long their orbits last. It follows from what is known of each
spacecraft (such as its dry mass, drag area, and propulsion) and assumptions
common to the design, and responds at once.

A design sweep varies up to four parameters of the satellites and constellations
of a design, such as an altitude, a number of satellites, and a field of regard.
In the web app, list the values of each separated by commas (`500, 600, 700`), or
as a range of `start:end:step` (`500:700:100`).
The web app compares its designs by two metrics, marks those that no other design
beats (the Pareto front), and applies the one chosen to the current design. TAT-C
has no costs of its own: a sweep estimates the cost of each design from those
given for development, production, launch, and operations.

Signed-in users save designs and analysis runs to their account (in a SQLite
database on the server): a saved run keeps its request, its design, and the
summary of its results, with the version of TAT-C that gave them, so runs of
an analysis can be compared side by side and run again.

Each analysis has endpoints to enqueue it (`POST`), retrieve its results
(`GET .../{task_id}`), and retrieve an animated CZML document
(`GET .../{task_id}/czml`), except of a design sweep. `POST /validate/space-system` validates a satellite
or constellation and summarizes its members.

Satellites of past and present programs can be loaded from the TAT-C system
catalog (`tatc.catalog`): `GET /catalog/systems` lists its satellite systems,
and `POST /catalog/systems/{system_id}/build` builds the selected spacecraft
with their cataloged instruments, storage, and transmitters. The catalog's orbits are idealized (orbit
planes, repeat ground tracks, and geostationary slots), so each spacecraft's
orbit is replaced by its current general perturbations (GP) elements from
CelesTrak, which coordinates satellites across systems. Elements come from
the cached CelesTrak group (see `TATC_CELESTRAK_GROUP` below) or, for a
spacecraft outside of it, a query for that one object. Each query result,
including "no data" for decayed objects, is cached for two hours. Spacecraft
without GP elements keep their cataloged orbits, with a warning.

`GET /catalog/networks` lists the ground station networks of the catalog (NASA's
Near Earth Network, NOAA's stations, and those of commercial services), whose
stations can be added to latency analyses. NASA's Space Network is left out, as
its terminals receive data through relay satellites: `GET /catalog/relays` lists
those of the catalog (NASA's Tracking and Data Relay Satellites) as relays.

Instruments of the TAT-C instrument catalog can also be added to any
satellite or constellation: `GET /catalog/instruments` lists the instruments
that TAT-C analyzes, including limb sounders and radio occultation and GNSS
reflectometry receivers,
and `POST /catalog/instruments/{entry_id}/add` adds a configuration to a
satellite or constellation. Each configuration is built for the satellite's
orbit, the analysis time step, and (for scheduled tilts) the analysis period.
It also sets the satellite's attitude to the validated one, which orients the
satellite's other instruments too, so the response reports when the attitude
changes.

## API Endpoints

All endpoints except those under `/auth` require a signed-in user (see
[Authentication](#authentication)). A running server documents every
endpoint interactively at `/docs`, and the documentation (see
[Documentation](#documentation)) includes a schema reference of the request
and response bodies.

| Endpoint | Description |
| --- | --- |
| `POST /analyze/{analysis}` | Enqueue an analysis (`coverage`, `coincidence`, `soundings`, `swaths`, `latency`, `overflight`, `tasking`, `matchups`, or `sweep`) and respond with its task identifiers |
| `GET /analyze/{analysis}/{task_id}` | Retrieve the results of a completed analysis |
| `GET /analyze/{analysis}/{task_id}/czml` | Retrieve the animated results of a completed analysis (other than a `sweep`) as a CZML document |
| `POST /analyze/orbit-track`, `POST /analyze/ground-track` | Enqueue orbit tracks or ground tracks (with `GET .../{task_id}` to retrieve them) |
| `GET /tasks/{task_id}/status` | Get the status of a task |
| `GET /tasks/{group_id}/progress` | Get the progress of a group of parallel tasks |
| `POST /tasks/{task_id}/revoke` | Cancel a task (and, with `group_id`, its group of parallel tasks) |
| `POST /generate/points`, `POST /generate/cells` | Generate points or cells (GeoJSON) |
| `GET /generate/countries` | List the countries available as regions |
| `POST /generate/region` | Get the outline of a region (GeoJSON) to display it |
| `POST /validate/space-system` | Validate a satellite or constellation and summarize its members |
| `POST /size/spacecraft` | Size the spacecraft of satellites and constellations: propellant, mass, power, and orbit lifetime |
| `GET /catalog/systems`, `POST /catalog/systems/{system_id}/build` | List and build satellite systems of the TAT-C system catalog |
| `GET /catalog/networks` | List ground station networks of the TAT-C system catalog, with their stations |
| `GET /catalog/surface-networks` | List networks of surface stations and weather radars of the TAT-C system catalog |
| `GET /catalog/relays` | List data relays of the TAT-C system catalog |
| `GET /catalog/instruments`, `POST /catalog/instruments/{entry_id}/add` | List and add instruments of the TAT-C instrument catalog |
| `GET /celestrak/search` | Search CelesTrak for orbital elements by name or catalog number |
| `GET /cesium/token` | Get the Cesium access token of the GUI |
| `GET /auth/me`, `GET /auth/token` | Get the current user, or the ID token of the current session |
| `GET`, `POST /designs`; `GET`, `PUT`, `DELETE /designs/{id}` | List, save, get, replace, and delete the user's saved designs |
| `GET`, `POST /runs`; `GET`, `PATCH`, `DELETE /runs/{id}` | List (with summaries, optionally by `analysis`), save, get, rename, and delete the user's saved analysis runs |

Responses are JSON, or MessagePack for requests with the header
`Accept: application/x-msgpack`.

## Configuration

The web application is configured with environment variables, typically set
in a `.env` file in the project root directory. The Manual Docker Containers
and Python development methods (see [Development](#development) below) read
the `.env` file directly. The compose files instead set the application's
environment variables themselves, filling in a few values (such as
`TATC_CESIUM_TOKEN` and, for deployment, credentials) from the `.env` file in
the same directory.

For local development without sign in, a minimal `.env` file is:
```
TATC_AUTH=none
TATC_CESIUM_TOKEN=your alphanumeric access token here
```

### Cesium Access Token and Assets

The client-side Cesium geospatial visualization requires an access token
from <https://cesium.com/ion/tokens>. After creating an account, you *must*
add the Asset "Blue Marble Next Generation July, 2004" from the Asset Depot
(ID 3845) to the account assets to enable visualization.

Set `TATC_CESIUM_TOKEN` in the `.env` file to the access token:
```
TATC_CESIUM_TOKEN=your alphanumeric access token here
```

### Environment Variables

The web application references the following environment variables. Unless
using a compose file, set `TATC_BROKER` and `TATC_BACKEND` if the broker and
backend do not run at their defaults, to identify the protocol, credentials
(if required), domain name/URL, and port number of the broker and backend
components.

 * `TATC_BROKER`: broker connection string (default: `amqp://localhost:5672//`
   when running with Python, assuming a broker on the same machine;
   `amqp://guest:guest@broker:5672//` in the Docker images, assuming a
   container named `broker`)
 * `TATC_BACKEND`: backend connection string (default: `redis://localhost:6379/`
   when running with Python, assuming a backend on the same machine;
   `redis://backend:6379/` in the Docker images, assuming a container named
   `backend`)
 * `TATC_BROKER_SSL_CERT_REQS` / `TATC_BACKEND_SSL_CERT_REQS`: certificate
   verification of a TLS broker (`amqps://`) or backend (`rediss://`)
   connection: `REQUIRED` (default), `OPTIONAL`, or `NONE`
 * `TATC_BROKER_SSL_CA_CERTS`, `TATC_BROKER_SSL_CERTFILE`, and
   `TATC_BROKER_SSL_KEYFILE` (and the same for `TATC_BACKEND_`): optional
   paths of a custom certificate authority bundle and a client certificate
   and key for a TLS broker or backend connection
 * `TATC_AUTH`: authentication mode (default: `oidc`): `oidc` requires users to
   sign in with an OpenID Connect provider such as Dex (see
   [Authentication](#authentication)); `none` disables authentication for
   **local development only**
 * `TATC_OIDC_ISSUER`: OpenID Connect issuer URL (required for `oidc`), e.g. `https://example.com/dex`
 * `TATC_OIDC_CLIENT_ID`: OpenID Connect client identifier (default: `tatc-app`)
 * `TATC_OIDC_CLIENT_SECRET`: OpenID Connect client secret (required for `oidc`)
 * `TATC_PUBLIC_URL`: public base URL of the server, used to build the sign-in
   redirect URI `<TATC_PUBLIC_URL>/auth/callback` (default: inferred from requests)
 * `TATC_LOGIN_LIFETIME_SECONDS`: time until reauthentication required (default: `7200` seconds)
 * `TATC_SECRET`: secret used to sign session cookies (required for `oidc`)
 * `TATC_CESIUM_TOKEN`: Cesium access token
 * `TATC_CELESTRAK_GROUP`: CelesTrak group searched for orbital elements
   (default: `active`); the server downloads it at most once every two hours,
   per [CelesTrak's usage policy](https://celestrak.org/NORAD/documentation/gp-data-formats.php)
 * `TATC_CELESTRAK_CACHE_DIR`: directory in which the CelesTrak group (and
   objects queried by catalog number) are cached so restarts do not download
   them again (default: `tatc-app` in the system's temporary directory)
 * `TATC_CHUNK_SIZE`: number of points (or other items) analyzed by each
   parallel worker task (default: `250`); set it for the server, which splits
   analyses into tasks
 * `TATC_DATABASE`: path of the SQLite database of the designs and runs that
   users save (default: `data/tatc-app.db` in the working directory, created
   on first use; `/var/tatc-app/data/tatc-app.db` in the server image, where
   the compose files mount a named volume)

The server limits the work that each request may enqueue, so a shared
deployment stays responsive. Set these limits for the server:

 * `TATC_MAX_POINTS` / `TATC_MAX_CELLS`: maximum number of points / cells of
   an analysis or generation request, whether listed or generated (default:
   `100000` each). Independent of these, a grid may generate at most 5
   million candidate points or cells before it is clipped to its mask (a
   Fibonacci lattice counts over the whole globe; an equally spaced grid, over
   the bounds of its mask).
 * `TATC_MAX_ANALYSIS_DAYS`: maximum duration of an analysis period, in days
   (default: `366`)
 * `TATC_MAX_TRACK_POSITIONS`: maximum number of positions of an orbit or
   ground track request: its member satellites times its sample times
   (default: `200000`)
 * `TATC_MAX_LINKED_SATELLITES`: maximum number of satellites of a latency
   analysis with crosslinks, whose pairs grow with its square, and of its
   relay satellites (default: `100` each)
 * `TATC_MAX_FLOW_SAMPLES`: maximum number of time steps of a latency
   analysis with data volumes, over all of its satellites, and again without
   each member whose value it measures (default: `3000000`)
 * `TATC_MAX_VALUED_MEMBERS`: maximum number of members of a design
   (satellites or constellations, ground stations, and relays) whose value an
   analysis measures (default: `100`)
 * `TATC_MAX_SWEEP_DESIGNS`: maximum number of designs (combinations of
   values) of a design sweep (default: `200`), which counts as one running
   analysis
 * `TATC_MAX_SWEEP_POINTS`: maximum number of points of a design sweep, over
   all of its designs (default: `100000`)
 * `TATC_MAX_SOUNDINGS`: maximum number of soundings of an analysis, as
   estimated from its instruments and period (default: `250000`)
 * `TATC_MAX_SOUNDING_OBSERVATIONS`: maximum number of observations of points
   by soundings: each sounding observes every point within the radius. The
   server checks an estimate, and the workers the number, so set it for both
   (default: `2000000`)
 * `TATC_MAX_TASKING_REQUESTS`: maximum number of requests for images of a
   tasking analysis (default: `1000`)
 * `TATC_MAX_TASKING_LOAD`: maximum number of requests times satellites times
   days of a tasking analysis, times the number of schedules to measure the value of
   each member (default: `100000`, which takes five to ten minutes to schedule if all
   requests are close together, and much less otherwise)
 * `TATC_MAX_MATCHUP_SITES`: maximum number of sites (such as surface stations) of
   a matchup analysis (default: `2000`)
 * `TATC_MAX_MATCHUP_RADAR_LOAD`: maximum number of weather radars times satellites
   times days of a matchup analysis (default: `5000`, each of which takes a worker
   about 0.1 seconds)
 * `TATC_MAX_ACTIVE_ANALYSES`: maximum number of analyses (including orbit
   and ground tracks) each user may have
   running at once (default: `3`; `0` for no limit). Further analyses are
   refused (HTTP 429) until one finishes or is canceled. The server tracks
   running analyses in memory, so the limit applies per server process.
 * `TATC_GENERATION_TIMEOUT`: time (seconds) that a request waits for a
   worker to generate its points or cells before failing (HTTP 503)
   (default: `300`; `0` for no limit). Workers generate points and cells
   from their own queue (`generation`), so a request waits for the next free
   worker process rather than behind queued analyses.
 * `TATC_MAX_SAVED_ITEMS`: maximum number of saved designs, and of saved runs,
   of each user (default: `500` each)
 * `TATC_MAX_SAVED_BYTES`: maximum size of a saved design or run, as JSON
   (default: `2000000`)

Set these for both the server and workers:

 * `TATC_TASK_TIME_LIMIT`: time (seconds) after which a worker stops a task
   and records it as failed (default: `3600`; `0` for no limit). Workers
   enforce it with Celery's default (prefork) pool, not the `solo` pool.
 * `TATC_RESULT_EXPIRES`: time (seconds) for which the backend keeps task
   results (default: `86400`, one day). Results of an analysis are not
   available after they expire.

The compose files do not set these limits, so their defaults apply; to
change one, add it to the `environment` of the `server` (and, for the last
two, `worker`) service.

## Development

This section covers running TAT-C locally from source, for development and
testing. For running a publicly-accessible instance, see
[Deployment](#deployment) below instead.

Due to the architectural complexity and dependencies for the parallel
task-queuing system (Celery), we strongly recommend using Docker containers
to install and run TAT-C, either via Docker Compose (recommended) or manually
built containers. A pure-Python setup is also available for tighter
edit/reload cycles on the server or worker code.

### Docker Compose (Recommended)

Docker Compose can build and operate all four application components (server,
worker, broker, and backend) locally from one command. It is suitable for
individual workstation use because it does not rely on network access between
components.

The `compose.dev.yml` file is intended for **local development only**: it
runs the broker and backend without authentication or TLS and exposes their
ports directly on the host. Do not use it to deploy a publicly-accessible
instance; see [Deployment](#deployment) below for that.

Set `TATC_CESIUM_TOKEN` in the `.env` file (see
[Cesium Access Token and Assets](#cesium-access-token-and-assets)). Then,
from the project root directory, build and run the Docker compose file which
provides the server, worker, broker, and backend components:
```shell
docker compose -f compose.dev.yml up --build
```
(`--build` rebuilds the server and worker images after code changes.) The
client-side GUI is available at <http://localhost:8000/>, without sign in.
The broker's and backend's data (queued tasks and results) are not persisted
across `docker compose down` / `up`.

### Manual Docker Containers

Individual Docker containers can be built and run without Compose, for
example to test a single component in isolation or to run components across
multiple hosts by hand.

The broker and backend services can use the third-party Docker images
[rabbitmq](https://hub.docker.com/_/rabbitmq) and
[redis](https://hub.docker.com/_/redis), respectively. Specify the connection
strings for both in the `.env` file as described above. The server requires
sign in unless the `.env` file sets `TATC_AUTH=none` (see
[Configuration](#configuration)).

For the server application, first build the `tatc_server` Docker image from the
project root.
```shell
docker build --target tatc_server --tag tatc_server .
```
Next, run a Docker container for the server application (this example maps host
port 8000 to container port 8000).
```shell
docker run -it -p 8000:8000 --env-file=.env tatc_server
```
The client-side GUI is available at <http://localhost:8000/>. Note that the
server needs at least one worker to process tasks.

For the worker application, first build the `tatc_worker` Docker image from the
project root.
```shell
docker build --target tatc_worker --tag tatc_worker .
```
Next, run a Docker container for the worker application.
```shell
docker run -it --env-file=.env tatc_worker
```
The worker will connect to the broker and wait for new tasks to process.

### Python

To use Python directly for the server and worker, the broker and backend
components must already be running (e.g., see Manual Docker Containers above).
If they do not run on the same machine at their default ports, specify the
connection strings for both in the `.env` file as described above.

This requires Python 3.11 to 3.14. Install the web application and its
dependencies, including [TAT-C](https://github.com/code-lab-org/tatc), from
the project root:
```shell
pip install -c constraints.txt -e .
```

`constraints.txt` has the version of each dependency (including the optional ones)
that is tested and deployed: CI and the Docker images install these. `pyproject.toml`
has the range of versions that the application accepts. After changing the
dependencies there, or to upgrade them (with `--upgrade`), update the versions with
[uv](https://docs.astral.sh/uv/):
```shell
uv pip compile pyproject.toml --all-extras --universal --python-version 3.11 --no-annotate -o constraints.txt
```

For local development without sign in, set `TATC_AUTH=none` in the `.env`
file (see [Configuration](#configuration)). To start the TAT-C server
application, run the command from the project root (to reload the server when
a file of `src` changes; the server serves the GUI from
`src/tatc_app/static`, part of the package):
```shell
uvicorn tatc_app.main:app --reload --reload-dir src
```
The client-side GUI is available at <http://localhost:8000/>. It is plain
JavaScript, without a build step: ES modules (`src/tatc_app/static/*.js`)
loaded from `main.js`, which sets them up in order once the page loads, with
libraries (such as Cesium, jQuery, and lodash) from CDNs as globals.

To start the TAT-C worker application, run the command:
```shell
celery -A tatc_app.worker worker --loglevel=INFO
```
The worker will connect to the broker and wait for new tasks to process. Note
that Celery does not currently support concurrency on Windows. Try using the
`solo` pool option (which does not perform parallel processing):
```shell
celery -A tatc_app.worker worker --loglevel=INFO --pool=solo
```

### Documentation

The documentation (this README and a schema reference of the API's request
and response bodies) is built with Sphinx. Install the `docs` optional
dependencies, then generate the documentation from the `docs` directory:
```shell
pip install -c constraints.txt -e ".[docs]"
cd docs
make html
```
The pages are written to `docs/_build/html`. Each push to `main` builds the
documentation and publishes it to GitHub Pages at
<https://code-lab-org.github.io/tatc-app/> (see
`.github/workflows/docs.yml`), and pull requests build it to check it: the
build fails on any warning, such as a reference to a renamed schema.

### Testing

Install the `dev` optional dependencies and run the test suite from the
project root:
```shell
pip install -c constraints.txt -e ".[dev]"
pytest
```

By default, tests run Celery tasks eagerly (in-process) with an in-memory
result backend, so they do not require a broker, backend, or worker (see
`tests/conftest.py`). To instead run tests against a running broker, backend,
and worker (configured by `TATC_BROKER` and `TATC_BACKEND`), set
`TATC_TEST_LIVE=1`.

To run the tests in a process per CPU, and report the code they cover
(modules not fully covered, with the lines missed):
```shell
pytest -n auto --cov=tatc_app
```

Shared test fixtures are in `tests/base.py` (`TatcTestCase`, whose
`analysis_result` runs an analysis and gets its result, and the elements of
the ISS used by most tests) and `tests/fakes.py` (fake CelesTrak downloads).

Browser tests (`tests/browser`) drive the web app in a browser with
Playwright: they run each type of analysis, save and run again designs and
runs, and check the summary charts. They are skipped unless
`TATC_BROWSER_TESTS=1`, as they need a browser and internet access (the app
loads Cesium and other libraries from CDNs). Install the `browser` optional
dependencies and a browser, then run them:
```shell
pip install -c constraints.txt -e ".[dev,browser]"
playwright install chromium
TATC_BROWSER_TESTS=1 pytest tests/browser -n 4
```
To use an installed browser instead of Playwright's, set
`TATC_BROWSER_CHANNEL` (for example, `chrome` or `msedge`). Each test process
(`-n`) runs its own server, without sign in and with tasks run eagerly (see
`tests/browser/serve.py`), and its own browser: 4 processes take about half
the time of one with CPUs to spare, but time out on 4 CPUs or fewer (as in
CI), where one process is as fast. CI shares the tests among four machines
instead: `TATC_BROWSER_SHARD=1/4` runs every fourth test from the first, up to
`4/4`. To change the number of machines, edit `shard` in the workflow.

Most of the time of these tests is spent drawing the globe, which CI does
without a GPU. Mark a test `@pytest.mark.no_globe` if it does not need the globe,
such as one of forms: the globe is then not drawn, and script errors of drawing
it are not found. Leave the marker out of tests that show something on the globe
that no other test does.

The [Tests](https://github.com/code-lab-org/tatc-app/blob/main/.github/workflows/test.yml)
workflow checks the code style and runs the tests (with their coverage in the
job summary) on every pull request, and before the images are built and
pushed on every push to `main` and every release, so code that fails its tests
is not deployed.

### Code Style

This project uses the black code style and isort import ordering, applied
from the project root:
```shell
black .
isort .
```
Pylint checks the Python code (with the rules in `pyproject.toml`), and ESLint
the JavaScript (with those in `eslint.config.mjs`), which needs
[Node.js](https://nodejs.org) but no other installation:
```shell
pylint src/tatc_app
npx eslint@10.17.0 src/tatc_app/static
```

### Changelog

Notable changes are recorded in
[CHANGELOG.md](https://github.com/code-lab-org/tatc-app/blob/main/CHANGELOG.md).
Add an entry under **Unreleased** with each change. To release a version,
rename that section to the new version and date, set `__version__` in
`src/tatc_app/__init__.py` to match, and start a new **Unreleased** section.
Once that is merged, tag the merge commit `vX.Y.Z` and publish a GitHub
release for the tag, which deploys it (see [Auto-deploy](#auto-deploy)).

## Deployment

Production deployments should use `compose.server.yml` and `compose.worker.yml`
instead of `compose.dev.yml`. Unlike the development file, these:
 * terminate TLS at a [Traefik](https://traefik.io/traefik/) reverse proxy so the
   GUI, broker, and backend are only reachable over HTTPS/AMQPS/TLS-Redis;
 * require authenticated broker and backend connections (no `guest` account or
   unauthenticated Redis access); and
 * persist the RabbitMQ, Redis, and Dex (user sign in) data, and the designs
   and runs that users save (the `tatc-app-data` volume, which holds the
   SQLite database: back it up to keep users' work), in named Docker volumes
   across restarts.

`compose.server.yml` runs the reverse proxy, server, worker, broker, and
backend on a single host and is suitable for most deployments.
`compose.worker.yml` runs an additional worker-only instance (for example,
on a separate machine) that connects to the broker and backend already
started by `compose.server.yml`.

Before running `compose.server.yml`, point the `TATC_DOMAIN` DNS record at
the server host and ensure ports 80, 443, 5671, and 6380 are reachable from
the Internet — Traefik uses the TLS-ALPN-01 challenge on port 443 to issue
Let's Encrypt certificates, and certificate issuance will fail otherwise.

Unlike `compose.dev.yml`, none of the environment variables below have
usable defaults — deployment will fail to start (or start insecurely) if
they are not set. Provide them via a `.env` file in the same directory as
the relevant compose file.

### Server Deployment

Run `docker compose -f compose.server.yml up` on the host that will serve
the GUI/API, broker, and backend. It requires:

 * `TATC_DOMAIN`: public domain name used to route and issue TLS certificates
   for the GUI/API (HTTPS), broker (AMQPS), and backend (TLS Redis)
 * `ACME_EMAIL`: contact email used when requesting Let's Encrypt TLS
   certificates
 * `BROKER_USER` / `BROKER_PASSWORD`: credentials for the RabbitMQ broker;
   `compose.server.yml` creates this account via `RABBITMQ_DEFAULT_USER` /
   `RABBITMQ_DEFAULT_PASS` and uses it to build the server's `TATC_BROKER`
   connection string
 * `BACKEND_USER` / `BACKEND_PASSWORD`: credentials for the Redis backend;
   these must match an enabled user in `redis.acl` (see below) and are used
   to build the server's `TATC_BACKEND` connection string
 * `TATC_SECRET`: secret used to sign session cookies — set this to a long,
   random value
 * `TATC_OIDC_CLIENT_SECRET`: secret shared by the server and Dex to
   authenticate the server as a Dex client — set this to a long, random value
 * `TATC_ADMIN_EMAIL` / `TATC_ADMIN_PASSWORD_HASH`: email and bcrypt password
   hash of a user who signs in with Dex (see [Authentication](#authentication))
 * `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` (optional): credentials of a
   GitHub OAuth app for users to sign in with GitHub (see
   [Authentication](#authentication))
 * `GITHUB_ORGS` (optional): comma-separated GitHub organizations whose members
   may sign in with GitHub, e.g. `code-lab-org` (default: any GitHub user)
 * `TATC_CESIUM_TOKEN`: Cesium access token (see
   [Cesium Access Token and Assets](#cesium-access-token-and-assets) above)

`compose.server.yml` sets `TATC_LOGIN_LIFETIME_SECONDS` to `7200` (two
hours); edit it there to change the time until users must sign in again.

`compose.server.yml` and `compose.worker.yml` pull the `tatc-server` and
`tatc-worker` images from the GitHub Container Registry (GHCR) rather than
building them locally. The
[Build and push GHCR images](https://github.com/code-lab-org/tatc-app/blob/main/.github/workflows/ghcr-push-image.yml)
workflow builds and pushes them on every push to `main` (or when run
manually), tagged with the commit SHA, and on every published release, also
tagged with its version (for example, `2.3.0` for the release `v2.3.0`) and,
unless it is a pre-release, `latest`. Leave
`TATC_SERVER_IMAGE_TAG` / `TATC_WORKER_IMAGE_TAG` unset (or `latest`) to run
the latest release, as [Auto-deploy](#auto-deploy) expects, or pin them in
`.env` to a version or commit SHA for a reproducible, rollback-able deploy that
auto-deploy will then keep redeploying rather than moving off of.

### Authentication

The server deployment authenticates users with [Dex](https://dexidp.io), an
OpenID Connect provider that runs alongside the server (`compose.server.yml`)
at `https://<TATC_DOMAIN>/dex` and is configured by `dex.yaml`. Users sign in
through Dex with either:

 * **Email and password** of users listed under `staticPasswords` in
   `dex.yaml`. The template defines one user whose email and bcrypt password
   hash come from `TATC_ADMIN_EMAIL` and `TATC_ADMIN_PASSWORD_HASH`. Create a
   hash with, for example, `htpasswd -bnBC 10 "" 'your password' | tr -d ':\n'`
   or `python -c "import bcrypt; print(bcrypt.hashpw(b'your password', bcrypt.gensalt()).decode())"`,
   and wrap it in single quotes in `.env` (it contains `$` characters):
   `TATC_ADMIN_PASSWORD_HASH='$2b$10$...'`. Add more users to `dex.yaml` in
   the same way.
 * **GitHub**, using a GitHub OAuth app (GitHub settings, Developer settings,
   OAuth Apps) with the authorization callback URL
   `https://<TATC_DOMAIN>/dex/callback`; set its credentials as
   `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` (GitHub sign in is disabled
   when `GITHUB_CLIENT_ID` is not set). To allow only members of GitHub
   organizations, set `GITHUB_ORGS` to a comma-separated list of them, e.g.
   `GITHUB_ORGS=code-lab-org`. Register the OAuth app under that organization
   (its settings, OAuth Apps): if the organization restricts third-party
   application access, an app it does not own must be approved by an
   organization owner before Dex can see its members.

Any user who signs in through Dex can use the application. See the
[Dex connectors](https://dexidp.io/docs/connectors/) to sign in with other
identity providers (for example, an institutional OpenID Connect, SAML, or
LDAP provider). Dex stores its state in the `tatc-dex-data` Docker volume.

Signed-in users can choose **Copy API token** in the user menu to copy an ID
token that authenticates programmatic API requests until it expires (8 hours),
for example:
```shell
curl -H "Authorization: Bearer <token>" https://<TATC_DOMAIN>/auth/me
```

Previous versions stored user accounts in a SQLite database in the `tatc-data`
Docker volume, which is no longer used and may be removed
(`docker volume rm tatc-data`).

A `redis.acl` file must also exist alongside `compose.server.yml`: see
[Redis ACL File](#redis-acl-file) below.

### Worker Deployment

Run `docker compose -f compose.worker.yml up` on each additional host that
should process tasks for a broker/backend already started by
`compose.server.yml`. It requires only the connection credentials — none of
the authentication settings, `TATC_CESIUM_TOKEN`, or `ACME_EMAIL`, which the
worker does not use:

 * `TATC_DOMAIN`: same public domain name as the server deployment, used to
   reach the broker (AMQPS) and backend (TLS Redis) through Traefik
 * `BROKER_USER` / `BROKER_PASSWORD`: same broker credentials as the server
   deployment
 * `BACKEND_USER` / `BACKEND_PASSWORD`: same backend credentials as the
   server deployment

### Redis ACL File

The Redis backend in `compose.server.yml` is started with `--aclfile` pointing
at a `redis.acl` file (mounted read-only from the project root), so a
`redis.acl` file must exist alongside `compose.server.yml` before deployment.
This file must define a user whose name and password match `BACKEND_USER`
and `BACKEND_PASSWORD` above. Copy the template `redis.acl.example`:
```shell
cp redis.acl.example redis.acl
```
which contains:
```
user default off
user username on >password ~* &* +@all -@admin -@dangerous
```
Replace `username` and `password` with the actual `BACKEND_USER` and
`BACKEND_PASSWORD` values before deploying. Treat `redis.acl` as a secret:
`.gitignore` lists it so it is not committed by accident, and changes to it
do not block [Auto-deploy](#auto-deploy).

Earlier versions tracked `redis.acl` itself in the repository. To upgrade a
deployment whose `redis.acl` holds real credentials, keep a copy while
updating the checkout (the update removes the tracked file), then restore it:
```shell
cp redis.acl redis.acl.local
git checkout -- redis.acl
git pull --ff-only
mv redis.acl.local redis.acl
```

### Auto-deploy

`.github/workflows/deploy.yml` redeploys the server host over SSH when a
release is published: only releases are deployed, not pushes to `main`. To
deploy, tag the release commit `vX.Y.Z` (see [Changelog](#changelog)) and
publish a GitHub release for the tag. `ghcr-push-image.yml` then tests the
release, builds and pushes its images, and calls `deploy.yml`; a release that
fails its tests deploys nothing, and a pre-release is not deployed. Run
`deploy.yml` by hand (`workflow_dispatch`) to redeploy the latest release.

Either way, it runs `config/deploy/deploy.sh` on the instance,
which checks out the latest release (the highest `vX.Y.Z` tag, without a
pre-release suffix such as `-rc1`), pulls the images and restarts the
containers (`docker compose -f compose.server.yml pull` and `up -d`), and
prunes unused images. It fails loudly rather than overwriting anything if the
checkout has local changes to tracked files that the release changes.

Because GitHub-hosted runners don't have a small, stable IP range, this means
opening inbound port 22 on the instance broadly rather than allowlisting
GitHub. To keep that safe, the deploy key is restricted with a forced
command, so even a leaked key can only run that one script:

1. On the EC2 instance, in the deploy user's `~/.ssh/authorized_keys`
   (that user needs passwordless `docker`/`docker compose` access and a
   checkout of this repo with `.env` already in place):

   ```
   command="/path/to/repo/config/deploy/deploy.sh",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA...
   ```

2. Generate a dedicated deploy keypair (don't reuse a personal key) and add
   the public half as shown above:

   ```bash
   ssh-keygen -t ed25519 -f deploy_key -N "" -C "tatc-app-deploy"
   ```

3. Capture the instance's host key from a trusted channel (e.g. the EC2
   console's system log, or a `ssh-keyscan` run over a connection you already
   trust) - don't just accept whatever a first connection presents, since
   that defeats host verification entirely:

   ```bash
   ssh-keyscan -H <host> > known_hosts
   ```

4. In the repo's GitHub Actions settings, add:
   - Repository variables: `DEPLOY_SSH_HOST`, `DEPLOY_SSH_USER`
   - Repository secrets: `DEPLOY_SSH_KEY` (private half of `deploy_key`),
     `DEPLOY_SSH_KNOWN_HOSTS` (contents of `known_hosts`)

## License

This project is distributed under the
[BSD 3-Clause License](https://github.com/code-lab-org/tatc-app/blob/main/LICENSE).

## Contact

Paul T. Grogan <paul.grogan@asu.edu>

## Acknowledgements

This project was supported in part by the National Aeronautics and Space
Administration (NASA) Earth Science Division (ESD) Earth Science Technology
Office (ESTO) Advanced Information Systems Technology (AIST) program under
grant numbers: NNX17AE06G, 80NSSC17K0586, 80NSSC20K1118, 80NSSC21K1515,
80NSSC22K1705 and 80NSSC24K0575 and NASA Jet Propulsion Laboratory
contracts: 1074657, 1689594, 1686623, 1705655.