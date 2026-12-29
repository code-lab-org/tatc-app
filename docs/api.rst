Schema Reference
================

The request and response bodies of the API endpoints. Fields are listed by
their Python names: requests also accept the camel case aliases
(for example, ``instrumentColors`` for ``instrument_colors``) of models
derived from ``CamelModel``. A running server also documents every endpoint
interactively at ``/docs``.

Satellites, constellations, instruments, and orbits are the schemas of the
`TAT-C library <https://tatc.readthedocs.io>`_ (``tatc.schemas``).

Tasks
-----

Analyses and tracks run as tasks: an endpoint enqueues a task and responds
with its identifiers, and the results are retrieved once it completes.

.. autopydantic_model:: tatc_app.celery.schemas.CeleryTask

.. autopydantic_model:: tatc_app.celery.schemas.CeleryResultStatus

.. autopydantic_model:: tatc_app.celery.schemas.CeleryResultProgress

Analyses
--------

Requests of all analyses share the satellites, analysis period, and display
options of ``AnalysisRequest``, and results with animations share the
member tracks of ``AnimatedResult``.

.. autopydantic_model:: tatc_app.analysis.schemas.AnalysisRequest

.. autopydantic_model:: tatc_app.analysis.schemas.PointsCellsAnalysisRequest

.. autopydantic_model:: tatc_app.analysis.schemas.AnimatedResult

Results of coverage and latency analyses include a summary over their points:
shares of the region, and distributions of the points' statistics, weighted
by the area each point represents for points equally spaced in latitude and
longitude (see ``Weighting``).

.. autopydantic_model:: tatc_app.analysis.summary.Distribution

.. autopydantic_model:: tatc_app.analysis.summary.Histogram

.. autopydantic_model:: tatc_app.analysis.summary.CoverageCurve

Coverage and Revisit
^^^^^^^^^^^^^^^^^^^^

.. autopydantic_model:: tatc_app.coverage.schemas.CoverageAnalysisRequest

.. autopydantic_model:: tatc_app.coverage.schemas.CoverageAnalysisResult

.. autopydantic_model:: tatc_app.analysis.summary.CoverageSummary

A coverage analysis may also assess sampling sufficiency (``sufficiency`` of
its request): how well the observations of each point estimate the mean of a
field over the analysis period, for a field with a decorrelation time, and how
they spread in time and local time of day.

.. autopydantic_model:: tatc_app.coverage.schemas.SufficiencyOptions

.. autopydantic_model:: tatc_app.analysis.summary.SufficiencySummary

A coverage (or coincidence) analysis may also size the ground samples of
observations (``sample_size`` of its request): the larger of each
observation's pixel and pixel spacing, along and across track, for
instruments with pixels. Coverage results summarize the sizes of each point's
observations; a maximum sample size drops coarser observations before
coverage (or coincidence) is computed.

.. autopydantic_model:: tatc_app.coverage.schemas.SampleSizeOptions

.. autopydantic_model:: tatc_app.analysis.summary.SampleSizeSummary

A coverage, coincidence, sounding, or latency analysis may also assess event response
(``event_response`` of its request), for events equally likely to begin at any
time of the analysis period: the time from the onset of an event at each point
to the start of its next observation (or coincidence), or none for an event
that begins during one. In a latency analysis, it is the time to the earliest
delivery of an observation made since the onset, each made at the time it is
``observed``: a long observation, as by a geostationary satellite, counts once,
which overestimates its response. Events after the last observation (or
delivery) of a point are not answered: they count toward the shares of events,
but not toward the response times.

.. autopydantic_model:: tatc_app.analysis.schemas.EventResponseOptions

.. autopydantic_model:: tatc_app.analysis.summary.EventResponseSummary

A coverage, coincidence, sounding, latency, tasking, or matchup analysis may also
measure the value of each member of the design (``member_value`` of its request): the
metrics of its summary with every member, and without each, one at a time. Members are
the satellites (or the satellites and constellations of the request) and, in latency
and tasking analyses, also the ground stations (and in a latency analysis, the
relays). The metrics are the same
as those of an analysis of the design without the member. Members that can
stand in for each other each show little value, even if losing both costs much.
To value a candidate for a design, add it: its value is what the design gains.

.. autopydantic_model:: tatc_app.analysis.schemas.MemberValueOptions

.. autopydantic_model:: tatc_app.analysis.summary.MemberValueSummary

.. autopydantic_model:: tatc_app.analysis.summary.MemberValue

.. autopydantic_model:: tatc_app.analysis.summary.ValueMetrics

Soundings
^^^^^^^^^

``POST /analyze/soundings`` analyzes the soundings of limb, occultation, and
reflectometry instruments. Each is located at its representative tangent or
specular point and observes the points of the request within ``radius`` of it, so
the results have the statistics of a coverage analysis, with the same options but
for ground sample sizes. ``soundings`` counts those within the radius of each
point, while ``samples`` counts soundings that overlap in time once.

- An occultation lasts while the signal of a navigation satellite passes through
  the atmosphere, and counts at its representative time.
- A limb scan lasts its scan duration.
- A reflection is a sample of the reflected signal of a navigation satellite each
  ``reflection_step``, and lasts that long. Their number is thus a matter of the
  step.

Receivers track the navigation satellites of their ``constellations`` in the TAT-C
catalog (``gps``, ``galileo``, ``glonass``, and ``beidou``), in idealized orbits
from the start of the analysis. The number and pattern of occultations and
reflections are representative, but not the time and place of each one.

Every satellite of the request needs a sounder, and its other instruments have no
soundings. The other analyses instead skip sounders, and refuse satellites with no
other instrument. A latency analysis thus gives the latency of the observations of
the other instruments only, but its data volumes include the data rate of sounders,
as they share the storage and links of the satellite.

.. autopydantic_model:: tatc_app.soundings.schemas.SoundingAnalysisRequest

.. autopydantic_model:: tatc_app.soundings.schemas.SoundingAnalysisResult

.. autopydantic_model:: tatc_app.soundings.schemas.Soundings

.. autopydantic_model:: tatc_app.soundings.schemas.SoundingSource

.. autopydantic_model:: tatc_app.soundings.schemas.SoundingSummary

.. autopydantic_model:: tatc_app.soundings.schemas.SoundingCounts

.. autopydantic_model:: tatc_app.soundings.schemas.SourceCounts

.. autoclass:: tatc_app.soundings.schemas.SoundingKind
   :members:
   :undoc-members:

Tasking
^^^^^^^

``POST /analyze/tasking`` schedules the images of requested targets by agile
satellites. Each satellite points its first instrument that views targets, whose
field of regard is how far the satellite can point it (half to each side of
nadir), and any attitude of its design is not used. Between images it turns from
one target to the next, by its ``agility``.

Requests are scheduled one at a time, by ``order``, each at the earliest time that
leaves room for those already scheduled. This is quick, but not always the best
schedule, and it knows every request in advance: a satellite that learns of requests
as they begin may do worse. The outcome of each request is its ``status``.

With ``stations``, a satellite images a target only after a contact with a ground
station at which it can receive the request (``command_delay`` after its onset),
and delivers the image at its next contact. Images are not limited by power, data
storage, or the length of contacts, but ``max_images_per_orbit`` may stand for these.

The value of each member (``member_value``) is by a new schedule of every request
without it. As schedules are not always the best, one without a member may even be
slightly better. Each schedule counts toward the most work of a request
(``TATC_MAX_TASKING_LOAD``).

.. autopydantic_model:: tatc_app.tasking.schemas.TaskingAnalysisRequest

.. autopydantic_model:: tatc_app.tasking.schemas.ImagingRequest

.. autopydantic_model:: tatc_app.tasking.schemas.TaskingAnalysisResult

.. autopydantic_model:: tatc_app.tasking.schemas.Image

.. autopydantic_model:: tatc_app.tasking.schemas.TaskingSummary

.. autopydantic_model:: tatc_app.tasking.schemas.PrioritySummary

.. autopydantic_model:: tatc_app.tasking.schemas.SatelliteTasks

.. autoclass:: tatc_app.tasking.schemas.RequestStatus
   :members:
   :undoc-members:

Matchups
^^^^^^^^

``POST /analyze/matchups`` finds when satellites observe the same places as surface
stations, weather radars, and aircraft, whose measurements validate or complement
theirs. A matchup is a pass of a satellite: observations of a place by several of its
instruments at once are one matchup.

Stations and radars are those of ``networks`` of the system catalog (see ``GET
/catalog/surface-networks``), within any ``region``, and those listed as ``sites``
and ``radars``. They are taken to measure at all times, whatever the times at which
stations report. The coverage of a radar is where its beams reach the
``radar_height``, without terrain that blocks them, and a satellite matches it by
observing any of it: ``share`` is how much.

``flights`` are of aircraft through waypoints, along the shortest paths between them.
A satellite matches the parts of a path that it observes within
``max_time_difference`` of the aircraft there, before or after. Results also have the
sites within half of the ``swath_width`` of the path, and the radars whose coverage it
crosses.

.. autopydantic_model:: tatc_app.matchups.schemas.MatchupAnalysisRequest

.. autopydantic_model:: tatc_app.matchups.schemas.NetworkSelection

.. autopydantic_model:: tatc_app.matchups.schemas.Site

.. autopydantic_model:: tatc_app.matchups.schemas.Flight

.. autopydantic_model:: tatc_app.matchups.schemas.Waypoint

.. autopydantic_model:: tatc_app.matchups.schemas.MatchupAnalysisResult

.. autopydantic_model:: tatc_app.matchups.schemas.Matchups

.. autopydantic_model:: tatc_app.matchups.schemas.FlightPath

.. autopydantic_model:: tatc_app.matchups.schemas.FlightMatchup

.. autopydantic_model:: tatc_app.matchups.schemas.MatchupSummary

.. autopydantic_model:: tatc_app.matchups.schemas.GroupMatchups

.. autopydantic_model:: tatc_app.matchups.schemas.SatelliteMatchups

.. autoclass:: tatc_app.matchups.schemas.PlatformKind
   :members:
   :undoc-members:

Coincident Observations
^^^^^^^^^^^^^^^^^^^^^^^

A coincidence analysis finds the periods when at least ``min_platforms``
distinct platforms (member satellites, or satellites and constellations)
observe each point at once, within ``max_time_difference``, and gives the
statistics of coverage of those periods: its results and summary are those
of a coverage analysis, of coincidences rather than observations.

.. autopydantic_model:: tatc_app.coincidence.schemas.CoincidenceAnalysisRequest

.. autopydantic_model:: tatc_app.coincidence.schemas.CoincidenceAnalysisResult

Ground Track Swaths
^^^^^^^^^^^^^^^^^^^

A swath analysis samples the footprints of instruments every ``step``,
dissolved into segments that accumulate over the animation (``display``, by
default every ``step`` over the analysis period): swath segments are given
only over it. The footprints of conical instruments, and of pointed
instruments with ``is_swept``, cover their whole step. Those of other pointed
instruments are views at an instant, which leave gaps in their swaths, and in
the area observed, if their along-track field of view is narrower than the
ground covered in a ``step``.

With a ``region``, footprints are clipped to it and sampled over the whole
analysis period, to summarize the share of its area observed over time
(measured in an equal-area projection of the WGS 84 ellipsoid), its
observations (when any part of it is observed), and, with ``coincidence``,
the areas that two platforms observe in common within
``max_time_difference``. Without one, footprints are sampled only over the
animation.

.. autopydantic_model:: tatc_app.swaths.schemas.SwathAnalysisRequest

.. autopydantic_model:: tatc_app.swaths.schemas.SwathCoincidenceOptions

.. autopydantic_model:: tatc_app.swaths.schemas.SwathAnalysisResult

.. autopydantic_model:: tatc_app.swaths.summary.RegionSummary

.. autopydantic_model:: tatc_app.swaths.summary.SwathCoincidenceSummary

Data Latency
^^^^^^^^^^^^

A latency analysis finds the time from each observation to its first downlink:
at one of the ``stations``, through one of the ``relays``, or, with
``crosslinks``, by any satellite of the analysis to which its data can be
forwarded sooner. Satellites link whenever they have a line of sight, with any
number of others at once, and data rates are not limited.

An observation made during a contact is downlinked as ``during_contact`` sets,
by default at the end of the contact. Contacts with geostationary relay
satellites can last an hour or more, so choose ``immediate`` for data sent in
real time. A relay satellite is always in contact with the ground, unless its
relay names ``ground_stations``, which it must then see.

Data are ready to send after ``onboard_processing``, and available after
``processing`` on the ground, which counts toward the latency and the event
response (but not the ``downlinked`` time of the observation timeline).

With a ``data_flow``, latency follows from the volume of data rather than from
the timing of contacts alone. Each satellite generates data at the rate of its
``communications`` (or that of its instruments), stores them up to the
``storage`` of its ``resources``, and sends the oldest first, at the rate of its
transmitters (or the ``downlink_rate`` of its ``resources``). A link takes an
antenna of a ground station or relay, if these have ``communications`` (their
antennas are not limited otherwise), and satellites in contact with a station
whose antennas are all taken wait. Data generated while the storage is full are
lost, so an observation of them is never downlinked. Transmitters and receivers
must share a band.

Links are scheduled on a grid of time ``step``, which is the accuracy of times.
Data stored before a contact are sent from its start, whereas by timing alone
they are downlinked at its middle, so ample rates may give a slightly shorter
latency. A data flow cannot be combined with ``crosslinks`` between satellites,
nor with downlinks at the ``next`` contact.

.. autopydantic_model:: tatc_app.latency.schemas.LatencyAnalysisRequest

.. autopydantic_model:: tatc_app.latency.schemas.DataFlowOptions

.. autopydantic_model:: tatc_app.latency.schemas.LatencyAnalysisResult

.. autopydantic_model:: tatc_app.analysis.summary.LatencySummary

.. autopydantic_model:: tatc_app.analysis.summary.StationContacts

.. autopydantic_model:: tatc_app.analysis.summary.DeliveryRoutes

.. autopydantic_model:: tatc_app.analysis.summary.DataFlowSummary

.. autopydantic_model:: tatc_app.analysis.summary.SatelliteDataFlow

.. autopydantic_model:: tatc_app.analysis.summary.ReceiverDataFlow

.. autopydantic_model:: tatc_app.analysis.summary.VolumeCurve

Point Access (Overflight)
^^^^^^^^^^^^^^^^^^^^^^^^^

.. autopydantic_model:: tatc_app.overflight.schemas.OverflightAnalysisRequest

.. autopydantic_model:: tatc_app.overflight.schemas.OverflightAnalysisResult

Orbit and Ground Tracks
^^^^^^^^^^^^^^^^^^^^^^^

.. autopydantic_model:: tatc_app.tracking.schemas.OrbitTrackAnalysisRequest

.. autopydantic_model:: tatc_app.tracking.schemas.GroundTrackAnalysisRequest

Points, Cells, and Times
------------------------

Analyses of a region take points and cells as lists, or as specifications to
generate them.

.. autopydantic_model:: tatc_app.generation.schemas.PointGenerator

.. autopydantic_model:: tatc_app.generation.schemas.CellGenerator

.. autopydantic_model:: tatc_app.generation.schemas.TimeGenerator

Regions may be countries, by their ISO 3166-1 alpha-3 codes. The countries (as
``GET /generate/countries`` lists them) and their borders are those of Natural
Earth's 1:110m map, which omits the smallest countries.

.. autopydantic_model:: tatc_app.generation.schemas.Country

The outline of a region (a polygon, known shape, or country) displays it.

.. autopydantic_model:: tatc_app.generation.schemas.RegionOutlineRequest

.. autoclass:: tatc_app.generation.schemas.PointGeneratorMethod
   :members:
   :undoc-members:

.. autoclass:: tatc_app.generation.schemas.CellStrips
   :members:
   :undoc-members:

.. autoclass:: tatc_app.generation.masks.KnownShape
   :members:
   :undoc-members:

Validation
----------

.. autopydantic_model:: tatc_app.validation.router.SpaceSystemValidation

.. autopydantic_model:: tatc_app.validation.router.MemberSummary

Spacecraft Sizing
-----------------

``POST /size/spacecraft`` sizes the spacecraft of each satellite (or each member
of a constellation) with :func:`tatc.sizing.size_spacecraft`, from its
``resources`` and those of its instruments, and the ``assumptions`` common to all
(:class:`tatc.sizing.SpacecraftSizing`), which stand in for values its resources
do not give. A spacecraft needs a dry mass (or the mass of its instruments, and
their share of it), a design life, and a drag area (or a ballistic coefficient).

With a specific impulse, a spacecraft has propulsion: its propellant holds its
orbit against drag for its life, then lowers it to meet the rule of disposal
(by default, reentry within 25 years). Without one, its orbit must last its life
and still decay in time. The lifetime of an orbit is always that without
propulsion. As it depends most on solar activity, results also give it as if
activity stayed low or high.

A spacecraft that cannot be sized has the values ``missing``, or the
``problem``, in place of a ``size``. Design lives and time limits of disposal are
at most 100 years, and histories of solar activity are not supported.

.. autopydantic_model:: tatc_app.sizing.schemas.SizingRequest

.. autopydantic_model:: tatc_app.sizing.schemas.SizingOptions

.. autopydantic_model:: tatc_app.sizing.schemas.SystemSize

.. autopydantic_model:: tatc_app.sizing.schemas.SpacecraftSize

.. autopydantic_model:: tatc_app.sizing.schemas.OrbitLifetime

Design Sweeps
-------------

``POST /analyze/sweep`` analyzes every combination of the values of its
``parameters``: properties of the satellites and constellations of the request,
such as ``orbit.mean_altitude``, by their path in the schema and in SI units. The
results give the coverage of the region by all satellites of each design, with
the metrics of the summary of a coverage analysis, and the size and cost of the
satellites and constellations with swept parameters only. The others (such as
missions already flying) observe, but are not priced.

A combination that is not valid, such as with more orbit planes than satellites,
has a ``problem`` in place of results. The mean revisit and response times count
only the points that have one, so a design that observes less of the region may
have shorter times: compare them with the share ``observed``.

Costs are those given, in any currency, by the cost model of
:class:`tatc.tradespace.CostModel`. All satellites are built and launched at the
start of the mission, each orbit plane on its own launches (a train or mutual
orbiting group counts as one plane), and those with a design life shorter than
the mission are replaced at its end. Costs are not discounted, and the ground
segment is not included. Costs for each kg need the masses of the spacecraft: if
they are not known, or a spacecraft exceeds the mass of a launch, the ``notes`` of
the design tell so.

Results have no animation. A sweep does not analyze latency.

.. autopydantic_model:: tatc_app.sweep.schemas.SweepRequest

.. autopydantic_model:: tatc_app.sweep.schemas.SweepParameter

.. autopydantic_model:: tatc_app.sweep.schemas.SweepCosts

.. autopydantic_model:: tatc_app.sweep.schemas.SweepResult

.. autopydantic_model:: tatc_app.sweep.schemas.SweepSummary

.. autopydantic_model:: tatc_app.sweep.schemas.DesignResult

.. autopydantic_model:: tatc_app.sweep.schemas.DesignSize

.. autopydantic_model:: tatc_app.sweep.schemas.DesignCost

System and Instrument Catalogs
------------------------------

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogSatelliteSystem

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogSpacecraft

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogInstrument

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogBuildRequest

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogBuildResult

.. autopydantic_model:: tatc_app.system_catalog.systems.CatalogMember

.. autopydantic_model:: tatc_app.system_catalog.networks.CatalogGroundNetwork

.. autopydantic_model:: tatc_app.system_catalog.networks.CatalogStationGroup

.. autopydantic_model:: tatc_app.system_catalog.networks.CatalogStation

.. autopydantic_model:: tatc_app.system_catalog.networks.CatalogRelay

.. autopydantic_model:: tatc_app.system_catalog.surface.CatalogSurfaceNetwork

.. autopydantic_model:: tatc_app.system_catalog.instruments.CatalogInstrumentEntry

.. autopydantic_model:: tatc_app.system_catalog.instruments.CatalogConfiguration

.. autopydantic_model:: tatc_app.system_catalog.instruments.CatalogInstrumentRequest

.. autopydantic_model:: tatc_app.system_catalog.instruments.CatalogInstrumentResult

CelesTrak
---------

.. autopydantic_model:: tatc_app.celestrak.catalog.CelestrakSearchResult

.. autopydantic_model:: tatc_app.celestrak.catalog.CelestrakObject

Authentication
--------------

.. autopydantic_model:: tatc_app.auth.AuthInfo

.. autopydantic_model:: tatc_app.auth.User

Saved Designs and Runs
----------------------

Signed-in users save designs (as the GUI exports them) and analysis runs to
their account. A saved run keeps its request (to run it again), its design,
and the summary of its results (for coverage, coincidence, and latency
analyses, and swath analyses of a region), not the full results. It also keeps
the version of TAT-C that gave them, as results can change between versions.

.. autopydantic_model:: tatc_app.library.schemas.DesignInput

.. autopydantic_model:: tatc_app.library.schemas.DesignInfo

.. autopydantic_model:: tatc_app.library.schemas.SavedDesign

.. autopydantic_model:: tatc_app.library.schemas.RunInput

.. autopydantic_model:: tatc_app.library.schemas.RunUpdate

.. autopydantic_model:: tatc_app.library.schemas.RunInfo

.. autopydantic_model:: tatc_app.library.schemas.SavedRun
