"""
Limits on the work that requests may enqueue, so a shared deployment stays
responsive for all users. Most limits are configured by an environment
variable (see the README).

Limits are read through this module (for example, `limits.MAX_POINTS`)
rather than imported by name, so tests can change them.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import os
from datetime import timedelta


def _env_number(name: str, default: float) -> float:
    """
    Gets a non-negative number from an environment variable.

    Raises:
        ValueError: if the variable is set but not a non-negative number.
    """
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    number = float(value)
    # (which `nan` is not)
    if not number >= 0:  # pylint: disable=unnecessary-negation
        raise ValueError(f"{name} must be a non-negative number, got {value!r}.")
    return number


# maximum number of points (generated or listed) of an analysis or request
# to generate points
MAX_POINTS = int(_env_number("TATC_MAX_POINTS", 100_000))

# maximum number of cells (generated or listed) of an analysis or request to
# generate cells
MAX_CELLS = int(_env_number("TATC_MAX_CELLS", 100_000))

# maximum number of candidate points or cells generated before clipping them
# to a mask (a Fibonacci lattice counts over the whole globe, and an equally
# spaced grid covers the bounds of the mask), which bounds the memory and
# time of generation even when few candidates fall within the mask
MAX_GRID_CANDIDATES = 5_000_000

# maximum number of positions (member satellites times sample times) of a
# request for orbit or ground tracks
MAX_TRACK_POSITIONS = int(_env_number("TATC_MAX_TRACK_POSITIONS", 200_000))

# maximum duration of the analysis period
MAX_ANALYSIS_DURATION = timedelta(days=_env_number("TATC_MAX_ANALYSIS_DAYS", 366))

# maximum number of satellites of a latency analysis with crosslinks (whose
# pairs grow with its square), and of its relay satellites
MAX_LINKED_SATELLITES = int(_env_number("TATC_MAX_LINKED_SATELLITES", 100))

# maximum number of samples of the storage of satellites (their number times the
# time steps of the period) of a latency analysis with a data flow, and of those
# without each member whose value it measures, which workers keep in memory
MAX_FLOW_SAMPLES = int(_env_number("TATC_MAX_FLOW_SAMPLES", 3_000_000))

# maximum number of members of a design (satellites or constellations, ground
# stations, and relays) whose value an analysis measures
MAX_VALUED_MEMBERS = int(_env_number("TATC_MAX_VALUED_MEMBERS", 100))

# maximum number of designs of a design sweep, and of the points analyzed over
# all of them (designs times points)
MAX_SWEEP_DESIGNS = int(_env_number("TATC_MAX_SWEEP_DESIGNS", 200))
MAX_SWEEP_POINTS = int(_env_number("TATC_MAX_SWEEP_POINTS", 100_000))

# maximum number of soundings of an analysis (as estimated), and of the
# observations of points by them (points times the soundings within the radius)
MAX_SOUNDINGS = int(_env_number("TATC_MAX_SOUNDINGS", 250_000))
MAX_SOUNDING_OBSERVATIONS = int(
    _env_number("TATC_MAX_SOUNDING_OBSERVATIONS", 2_000_000)
)

# maximum number of requests for images of a tasking analysis, and of its load: the
# requests times satellites times days, with which the time to schedule grows
MAX_TASKING_REQUESTS = int(_env_number("TATC_MAX_TASKING_REQUESTS", 1000))
MAX_TASKING_LOAD = int(_env_number("TATC_MAX_TASKING_LOAD", 100_000))

# maximum number of sites (such as surface stations) of a matchup analysis, and of
# its load of weather radars: the radars times satellites times days, each of which
# takes about 0.1 seconds
MAX_MATCHUP_SITES = int(_env_number("TATC_MAX_MATCHUP_SITES", 2000))
MAX_MATCHUP_RADAR_LOAD = int(_env_number("TATC_MAX_MATCHUP_RADAR_LOAD", 5000))

# maximum number of flights of a matchup analysis
MAX_MATCHUP_FLIGHTS = 50

# maximum number of analyses each user may have running at once (0 for no limit)
MAX_ACTIVE_ANALYSES = int(_env_number("TATC_MAX_ACTIVE_ANALYSES", 3))

# time (seconds) after which workers stop a task that has not finished (0
# for no limit)
TASK_TIME_LIMIT = int(_env_number("TATC_TASK_TIME_LIMIT", 3600))

# time (seconds) that a request waits for a worker to generate its points or
# cells before giving up (0 for no limit)
GENERATION_TIMEOUT = _env_number("TATC_GENERATION_TIMEOUT", 300)

# time (seconds) for which the backend keeps task results
RESULT_EXPIRES = int(_env_number("TATC_RESULT_EXPIRES", 86400))

# maximum number of saved designs, and of saved runs, of each user
MAX_SAVED_ITEMS = int(_env_number("TATC_MAX_SAVED_ITEMS", 500))

# maximum size (bytes, as JSON) of a saved design or run
MAX_SAVED_BYTES = int(_env_number("TATC_MAX_SAVED_BYTES", 2_000_000))
