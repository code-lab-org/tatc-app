"""
Utility functions to resolve the points and cells of analysis requests.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from typing import Callable, List, Union

import geopandas as gpd
from celery.exceptions import TimeoutError as CeleryTimeoutError
from fastapi import HTTPException
from shapely.geometry import Point as GeoPoint
from shapely.geometry import shape
from tatc.schemas import Point
from tatc.utils.geometry import hash_geometry

from .. import limits
from ..utils.serialization import empty_frame, unpack_frame
from .schemas import Cell, CellGenerator, PointGenerator
from .tasks import generate_cells_task, generate_points_task


def _generate(enqueue: Callable) -> str:
    """
    Generates points or cells with a task, reporting invalid specifications
    (such as too many points or cells) as client errors.

    Args:
        enqueue (Callable): Function that enqueues the generation task.

    Raises:
        HTTPException: (422) if the specification is not valid, or (503) if
            no worker generated them within `limits.GENERATION_TIMEOUT`.

    Returns:
        str: The serialized points or cells.
    """
    result = enqueue()
    try:
        return result.get(timeout=limits.GENERATION_TIMEOUT or None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CeleryTimeoutError as exc:
        # nothing will read the result, so do not spend a worker on it
        result.revoke()
        raise HTTPException(
            status_code=503,
            detail="Timed out waiting for a worker to generate points or "
            "cells. Try again later.",
        ) from exc


def generate_points(generator: PointGenerator, as_geojson: bool = False) -> str:
    """
    Generates points from a generator specification (using a worker).

    Args:
        generator (PointGenerator): The specification.
        as_geojson (bool): `True`, to serialize the points as GeoJSON.

    Raises:
        HTTPException: (422) if the specification is not valid, for example
            if it generates more than `limits.MAX_POINTS` points, or (503)
            if no worker generates them in time.

    Returns:
        str: The packed (or GeoJSON serialized) points (with a `point_id` hash).
    """
    data = generator.model_dump(mode="json")
    return _generate(
        lambda: generate_points_task.delay(
            data["method"],
            generator.distance,
            generator.elevation,
            data["mask"],
            limits.MAX_POINTS,
            as_geojson,
        )
    )


def generate_cells(generator: CellGenerator, as_geojson: bool = False) -> str:
    """
    Generates cells from a generator specification (using a worker).

    Args:
        generator (CellGenerator): The specification.
        as_geojson (bool): `True`, to serialize the cells as GeoJSON.

    Raises:
        HTTPException: (422) if the specification is not valid, for example
            if it generates more than `limits.MAX_CELLS` cells, or (503)
            if no worker generates them in time.

    Returns:
        str: The packed (or GeoJSON serialized) cells (with a `cell_id` hash).
    """
    data = generator.model_dump(mode="json")
    return _generate(
        lambda: generate_cells_task.delay(
            generator.distance,
            generator.elevation,
            data["mask"],
            data["strips"],
            limits.MAX_CELLS,
            as_geojson,
        )
    )


def resolve_points(points: Union[List[Point], PointGenerator]) -> gpd.GeoDataFrame:
    """
    Resolves the points of a request, from either a generator specification
    or a list of points.

    Args:
        points (Union[List[Point], PointGenerator]): The points.

    Returns:
        geopandas.GeoDataFrame: The points, with columns `point_id` (the hash
            of the geometry, equal to the `target_hash` of observations) and
            `geometry` (and `id`, for a list of points).
    """
    if isinstance(points, PointGenerator):
        return unpack_frame(generate_points(points), empty_frame(["point_id"]))
    geometries = [GeoPoint(p.longitude, p.latitude, p.elevation) for p in points]
    return gpd.GeoDataFrame(
        {
            "point_id": [hash_geometry(g) for g in geometries],
            "id": [p.id for p in points],
        },
        geometry=geometries,
        crs="EPSG:4326",
    ).drop_duplicates("point_id", ignore_index=True)


def resolve_cells(cells: Union[List[Cell], CellGenerator]) -> gpd.GeoDataFrame:
    """
    Resolves the cells of a request, from either a generator specification
    or a list of cells.

    Args:
        cells (Union[List[Cell], CellGenerator]): The cells.

    Returns:
        geopandas.GeoDataFrame: The cells, with columns `cell_id` (the hash
            of the geometry) and `geometry`.
    """
    if isinstance(cells, CellGenerator):
        return unpack_frame(generate_cells(cells), empty_frame(["cell_id"]))
    geometries = [shape(cell.model_dump(exclude_none=True)) for cell in cells]
    return gpd.GeoDataFrame(
        {"cell_id": [hash_geometry(g) for g in geometries]},
        geometry=geometries,
        crs="EPSG:4326",
    ).drop_duplicates("cell_id", ignore_index=True)
