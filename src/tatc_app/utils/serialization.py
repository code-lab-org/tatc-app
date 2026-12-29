"""
Utilities to (de)serialize geospatial data frames: as GeoJSON to return them to
clients (`to_geojson`), and as compact columns to exchange them between the server
and tasks (`pack_frame`), several times faster to write and read.

GeoJSON has date times as ISO 8601 strings (UTC, millisecond precision) and
durations as seconds; missing values (`NaT`, `NaN`) are `null`.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from typing import Iterable, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pydantic import BaseModel

# OpenAPI metadata of endpoints that also respond with MessagePack (for
# requests with `Accept: application/x-msgpack`, see
# `msgpack_asgi.MessagePackMiddleware`)
MSGPACK_RESPONSES = {
    "200": {"content": {"application/json": {}, "application/x-msgpack": {}}}
}


def to_response_json(result: BaseModel) -> str:
    """
    Serializes the result of an analysis as its endpoint responds with it (by
    alias, without `None` values), so the endpoint returns the stored result
    as it is, without parsing and validating it again.

    Args:
        result (pydantic.BaseModel): The result.

    Returns:
        str: The JSON serialized result.
    """
    return result.model_dump_json(by_alias=True, exclude_none=True)


def empty_frame(
    columns: Iterable[str] = (),
    datetimes: Iterable[str] = (),
    timedeltas: Iterable[str] = (),
) -> gpd.GeoDataFrame:
    """
    Creates an empty geospatial data frame (in WGS 84), with columns.

    Args:
        columns (Iterable[str]): The columns (`geometry` is always last).
        datetimes (Iterable[str]): Those of date times (UTC).
        timedeltas (Iterable[str]): Those of durations.

    Returns:
        geopandas.GeoDataFrame: The empty data frame.
    """
    types = {
        **dict.fromkeys(datetimes, "datetime64[ns, UTC]"),
        **dict.fromkeys(timedeltas, "timedelta64[ns]"),
    }
    return gpd.GeoDataFrame(
        {
            column: pd.Series([], dtype=types.get(column, object))
            for column in columns
            if column != "geometry"
        },
        geometry=gpd.GeoSeries([], crs="EPSG:4326"),
    )


def to_geojson(gdf: gpd.GeoDataFrame) -> str:
    """
    Serializes a geospatial data frame to a GeoJSON feature collection.

    Args:
        gdf (geopandas.GeoDataFrame): The data frame.

    Returns:
        str: The GeoJSON serialized feature collection.
    """
    out = gdf.copy()
    for column in out.columns:
        if column == out.geometry.name:
            continue
        series = out[column]
        if pd.api.types.is_datetime64_any_dtype(series):
            out[column] = [
                None if pd.isna(t) else t.isoformat(timespec="milliseconds")
                for t in series.dt.tz_convert("UTC").dt.round("ms")
            ]
        elif pd.api.types.is_timedelta64_dtype(series):
            out[column] = series.dt.total_seconds()
    return out.to_json(show_bbox=False, drop_id=True, na="null")


def from_geojson(
    data: str,
    datetimes: Iterable[str] = (),
    timedeltas: Iterable[str] = (),
    columns: Optional[Iterable[str]] = None,
) -> gpd.GeoDataFrame:
    """
    Deserializes a GeoJSON feature collection to a geospatial data frame.

    Args:
        data (str): The GeoJSON serialized feature collection.
        datetimes (Iterable[str]): Columns to parse as date times (UTC).
        timedeltas (Iterable[str]): Columns to parse as durations (seconds).
        columns (Optional[Iterable[str]]): Columns of an empty result.

    Returns:
        geopandas.GeoDataFrame: The data frame.
    """
    features = json.loads(data).get("features", [])
    if len(features) == 0:
        gdf = empty_frame(columns or [])
    else:
        gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    for column in datetimes:
        if column in gdf.columns:
            gdf[column] = pd.to_datetime(gdf[column], utc=True, format="ISO8601")
    for column in timedeltas:
        if column in gdf.columns:
            gdf[column] = pd.to_timedelta(gdf[column].astype("float64"), unit="s")
    return gdf


def _pack_column(series: pd.Series) -> dict:
    """
    Packs a column: its `values`, and its `type` if of date times (values in
    milliseconds since 1970, as precise as GeoJSON) or durations (in seconds).
    """
    kind = None
    if pd.api.types.is_datetime64_any_dtype(series):
        kind = "datetime"
        times = series.dt.tz_convert("UTC").dt.round("ms").dt.tz_localize(None)
        values = pd.Series(times.to_numpy("datetime64[ms]").astype("int64"))
    elif pd.api.types.is_timedelta64_dtype(series):
        kind = "timedelta"
        values = series.dt.total_seconds()
    else:
        values = series
    missing = series.isna().to_numpy()
    if missing.any():
        values = values.astype(object).where(~missing, None)
    column = {"values": values.tolist()}
    return column if kind is None else {"type": kind, **column}


def _unpack_column(column: dict) -> pd.Series:
    """
    Unpacks a column (see `_pack_column`).
    """
    kind, values = column.get("type"), column["values"]
    if kind == "datetime":
        return pd.to_datetime(
            pd.Series(values, dtype="Int64"), unit="ms", utc=True
        ).dt.as_unit("us")
    if kind == "timedelta":
        return pd.to_timedelta(pd.Series(values, dtype="float64"), unit="s")
    return pd.Series(values, dtype=None if values else object)


def pack_frame(gdf: gpd.GeoDataFrame) -> str:
    """
    Serializes a geospatial data frame to pass it between the server and tasks,
    by column, with each distinct geometry once (such as a point, which has many
    observations). The index is not kept.

    Args:
        gdf (geopandas.GeoDataFrame): The data frame.

    Returns:
        str: The JSON serialized columns (see `unpack_frame`).
    """
    codes, geometries = pd.factorize(
        shapely.to_wkb(gdf.geometry.to_numpy(), hex=True), use_na_sentinel=True
    )
    return json.dumps(
        {
            "columns": {
                str(name): _pack_column(gdf[name])
                for name in gdf.columns
                if name != gdf.geometry.name
            },
            "geometries": list(geometries),
            # (-1 for none)
            "geometry": codes.tolist(),
        }
    )


def unpack_frame(
    data: str, empty: Optional[gpd.GeoDataFrame] = None
) -> gpd.GeoDataFrame:
    """
    Deserializes a geospatial data frame passed between the server and tasks.

    Args:
        data (str): The serialized data frame (see `pack_frame`).
        empty (Optional[geopandas.GeoDataFrame]): What to give for an empty data
            frame, whose columns may not be typed (see `empty_frame`).

    Returns:
        geopandas.GeoDataFrame: The data frame (in WGS 84).
    """
    packed = json.loads(data)
    if empty is not None and not packed["geometry"]:
        return empty.copy()
    # (the last, `None`, is that of the code -1)
    geometries = shapely.from_wkb([*packed["geometries"], None])
    return gpd.GeoDataFrame(
        {name: _unpack_column(column) for name, column in packed["columns"].items()},
        geometry=geometries[np.array(packed["geometry"], dtype=int)],
        crs="EPSG:4326",
    )


def concat(frames: Iterable[gpd.GeoDataFrame]) -> gpd.GeoDataFrame:
    """
    Concatenates geospatial data frames, ignoring empty ones.

    Args:
        frames (Iterable[geopandas.GeoDataFrame]): The data frames.

    Returns:
        geopandas.GeoDataFrame: The concatenated data frame (possibly empty).
    """
    frames = list(frames)
    non_empty = [frame for frame in frames if not frame.empty]
    if len(non_empty) == 0:
        return frames[0] if frames else empty_frame()
    return gpd.GeoDataFrame(pd.concat(non_empty, ignore_index=True), crs="EPSG:4326")
