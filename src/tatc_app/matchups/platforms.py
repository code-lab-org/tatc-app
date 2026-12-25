"""
Platforms that satellites match in matchup analyses: the stations of networks of
the TAT-C catalog, other sites and radars, and flights of aircraft.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import warnings
from datetime import datetime, timedelta
from typing import List, NamedTuple, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Geod
from shapely.geometry import Point
from tatc.catalog import RadarNetwork, SurfaceNetwork, get_system
from tatc.schemas import Trajectory

from ..generation.masks import resolve_mask
from ..generation.schemas import mask_spec
from .schemas import Flight, MatchupAnalysisRequest, NetworkSelection, PlatformKind

GEOD = Geod(ellps="WGS84")

OTHER_SITES = "Other sites"
OTHER_RADARS = "Other radars"

# most samples of the path of a flight, and the least time between them
PATH_SAMPLES = 1000
MIN_PATH_STEP = timedelta(seconds=1)

PLATFORM_COLUMNS = ["name", "station", "group", "kind"]


class Group(NamedTuple):
    """
    A network, or the other sites or radars of a request.
    """

    name: str
    kind: str


class Platforms(NamedTuple):
    """
    The sites and radars of a request.
    """

    # the groups, including any without a platform in the region
    groups: List[Group]
    # the sites, followed by the radars
    points: gpd.GeoDataFrame
    # the coverage of each radar, labeled by its index in `points`
    coverage: gpd.GeoDataFrame


def _build_network(
    selection: NetworkSelection, region: Optional[shapely.Geometry]
) -> tuple:
    """
    Builds the stations of a network of the catalog in a region.

    Raises:
        ValueError: if the network or any of its stations is unknown.
    """
    try:
        network = get_system(selection.id)
    except (KeyError, ValueError) as error:
        raise ValueError(f"No catalog network '{selection.id}'.") from error
    if not isinstance(network, (SurfaceNetwork, RadarNetwork)):
        raise ValueError(
            f"'{selection.id}' is not a network of surface stations or radars."
        )
    with warnings.catch_warnings():
        # (of stations outside of the region)
        warnings.simplefilter("ignore")
        stations = network.build(members=selection.members, region=region)
    return network, stations


def resolve_platforms(request: MatchupAnalysisRequest) -> Platforms:
    """
    Resolves the sites and radars of a request.

    Args:
        request (MatchupAnalysisRequest): The request.

    Raises:
        ValueError: if the region or a network is not valid.

    Returns:
        Platforms: The platforms.
    """
    region = None
    if request.networks:
        region = resolve_mask(mask_spec(request.region))
    groups = {PlatformKind.site.value: [], PlatformKind.radar.value: []}
    rows = {PlatformKind.site.value: [], PlatformKind.radar.value: []}

    def add(kind: PlatformKind, group: str, platforms: list, names: dict) -> None:
        groups[kind.value].append(Group(group, kind.value))
        for platform in platforms:
            station = platform.name if platform.name in names else None
            rows[kind.value].append(
                (names.get(station, platform.name), station, group, platform)
            )

    for selection in request.networks:
        network, stations = _build_network(selection, region)
        add(
            (
                PlatformKind.radar
                if isinstance(network, RadarNetwork)
                else PlatformKind.site
            ),
            network.name,
            stations,
            network.get_member_names(),
        )
    if request.sites:
        add(PlatformKind.site, OTHER_SITES, request.sites, {})
    if request.radars:
        add(PlatformKind.radar, OTHER_RADARS, request.radars, {})

    listed = [(kind, *row) for kind, kind_rows in rows.items() for row in kind_rows]
    points = gpd.GeoDataFrame(
        {
            "name": [row[1] for row in listed],
            "station": [row[2] for row in listed],
            "group": [row[3] for row in listed],
            "kind": [row[0] for row in listed],
        },
        geometry=[Point(p.longitude, p.latitude, p.elevation) for *_, p in listed],
        crs="EPSG:4326",
    )
    first = len(rows[PlatformKind.site.value])
    radars = [row[-1] for row in listed[first:]]
    coverage = gpd.GeoDataFrame(
        {"platform": range(first, len(listed))},
        geometry=[radar.compute_footprint(request.radar_height) for radar in radars],
        crs="EPSG:4326",
    )
    return Platforms(
        [group for kind_groups in groups.values() for group in kind_groups],
        points,
        # (a radar cannot see the height if its antenna is above its beams)
        coverage[~coverage.is_empty],
    )


def get_trajectory(flight: Flight) -> Trajectory:
    """
    Gets the trajectory of a flight, sampled along its path.
    """

    def sample(time_step: timedelta) -> Trajectory:
        return Trajectory.from_waypoints(
            [(point.longitude, point.latitude) for point in flight.waypoints],
            flight.start,
            flight.ground_speed,
            flight.altitude,
            time_step,
        )

    # (only its ends, to get its duration)
    ends = sample(timedelta(days=3650)).time
    return sample(max((ends[-1] - ends[0]) / PATH_SAMPLES, MIN_PATH_STEP))


def sample_path(flight: Flight, epoch: datetime) -> pd.DataFrame:
    """
    Samples the path of a flight.

    Args:
        flight (Flight): The flight.
        epoch (datetime.datetime): The reference time.

    Returns:
        pandas.DataFrame: The `time` (seconds since the epoch), `longitude`,
            `latitude`, and `altitude` of samples, and the `length` (meters over
            the ground) of the path that each represents, halfway to those next to
            it.
    """
    states = get_trajectory(flight)
    path = pd.DataFrame(
        {
            "time": [(time - epoch).total_seconds() for time in states.time],
            "longitude": states.longitude,
            "latitude": states.latitude,
            "altitude": states.altitude,
        }
    )
    legs = np.asarray(GEOD.line_lengths(path["longitude"], path["latitude"]))
    path["length"] = (np.append(legs, 0) + np.insert(legs, 0, 0)) / 2
    return path


def find_passed(
    path: pd.DataFrame, points: gpd.GeoDataFrame, distance: float
) -> List[int]:
    """
    Finds the points within a distance of a path.

    Args:
        path (pandas.DataFrame): The path (see `sample_path`).
        points (geopandas.GeoDataFrame): The points.
        distance (float): The distance (meters).

    Returns:
        List[int]: The labels of the points.
    """
    if points.empty:
        return []
    longitudes = path["longitude"].to_numpy()
    latitudes = path["latitude"].to_numpy()
    # (samples are at most this far from the closest place of the path between
    # them)
    reach = distance + 2 * path["length"].max()
    passed = []
    for label, point in points.geometry.items():
        # each sample as seen from the point: its azimuth and distance, which
        # keep the distance of a short leg close to the point
        azimuths, _, ranges = GEOD.inv(
            np.full(len(path), point.x),
            np.full(len(path), point.y),
            longitudes,
            latitudes,
        )
        if ranges.min() > reach:
            continue
        angles = np.radians(azimuths)
        line = shapely.LineString(
            np.column_stack([ranges * np.sin(angles), ranges * np.cos(angles)])
        )
        if line.distance(shapely.Point(0, 0)) <= distance:
            passed.append(int(label))
    return passed


def find_covered(path: pd.DataFrame, coverage: shapely.Geometry) -> np.ndarray:
    """
    Finds the samples of a path within an area, whose longitudes may be beyond
    180 degrees.

    Returns:
        numpy.ndarray: Whether each sample is within it.
    """
    return np.any(
        [
            shapely.contains_xy(coverage, path["longitude"] + turn, path["latitude"])
            for turn in (-360, 0, 360)
        ],
        axis=0,
    )
