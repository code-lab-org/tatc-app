"""
Footprints of instruments over the time steps of a swath analysis.

TAT-C sweeps the footprints of swept pointed instruments over each time step.
Those of a conical instrument are the arc it scans, widened by its motion over
an integration time (which its along-track field of view stands in for), and so
leave gaps between time steps longer than it. Here, the integration time is
that of the step.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import math
from datetime import timedelta
from typing import List, Optional, Union

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon
from tatc.analysis import collect_footprints
from tatc.schemas import ConicalInstrument, Satellite

from ..utils.serialization import concat

# the longest time (seconds) over which to sweep an arc at once: TAT-C moves it
# in a straight line, so those of longer steps are swept in parts
MAX_SWEEP = 30


class SweptConicalInstrument(ConicalInstrument):
    """
    A conical instrument whose footprint is the area its arc sweeps in a given
    time (or that of its along-track field of view, if longer).
    """

    sweep: float

    def _sweep_time(self, orbit_track):
        # (half the time, as the arc sweeps to either side of the footprint's)
        return np.maximum(super()._sweep_time(orbit_track), self.sweep / 2)


def _sweep(instrument: ConicalInstrument, seconds: float) -> SweptConicalInstrument:
    """
    Gets a conical instrument that sweeps its arc for a time. Its field of
    regard, within which TAT-C looks for the region, does not limit it, as the
    arc may reach the region before or after the time of its footprint.
    """
    fields = {name: getattr(instrument, name) for name in type(instrument).model_fields}
    return SweptConicalInstrument(
        **{**fields, "field_of_regard": 180, "sweep": seconds}
    )


def _select(
    members: List[Satellite], instrument_index: Optional[int], conical: bool
) -> List[Satellite]:
    """
    Gets the members with only their conical instruments, or only the others
    (of those analyzed), without the members that have none.
    """
    selected = []
    for member in members:
        instruments = [
            instrument
            for index, instrument in enumerate(member.instruments)
            if instrument_index in (None, index)
            and isinstance(instrument, ConicalInstrument) == conical
        ]
        if instruments:
            selected.append(member.model_copy(update={"instruments": instruments}))
    return selected


def collect_step_footprints(
    members: List[Satellite],
    times: pd.DatetimeIndex,
    step: timedelta,
    instrument_index: Optional[int] = None,
    region: Optional[Union[Polygon, MultiPolygon]] = None,
) -> gpd.GeoDataFrame:
    """
    Collects the valid footprints of members at times, each over a time step
    centered on its time.

    Args:
        members (List[tatc.schemas.Satellite]): The member satellites.
        times (pandas.DatetimeIndex): The times, in order.
        step (datetime.timedelta): The time step.
        instrument_index (Optional[int]): The instrument index, or `None` for all.
        region (Optional[Union[Polygon, MultiPolygon]]): The region to which
            to clip footprints, or `None` for all of them.

    Returns:
        geopandas.GeoDataFrame: The footprints that are valid and not empty.
    """

    def collect(satellites, sample_times, time_step):
        frame = collect_footprints(
            satellites,
            list(sample_times),
            instrument_index=None,
            mask=region,
            time_step=time_step,
        )
        if frame.empty:
            return frame
        return frame[frame.valid_obs & ~frame.geometry.is_empty]

    frames = []
    others = _select(members, instrument_index, conical=False)
    if others:
        frames.append(collect(others, times, step))
    conical = _select(members, instrument_index, conical=True)
    if conical:
        count = math.ceil(step.total_seconds() / MAX_SWEEP)
        part = step / count
        swept = [
            member.model_copy(
                update={
                    "instruments": [
                        _sweep(instrument, part.total_seconds())
                        for instrument in member.instruments
                    ]
                }
            )
            for member in conical
        ]
        # the middle of each part of each step
        parts = pd.DatetimeIndex(
            [time - step / 2 + part * (k + 0.5) for time in times for k in range(count)]
        )
        frame = collect(swept, parts, part)
        if count > 1 and not frame.empty:
            nearest = times.get_indexer(
                pd.DatetimeIndex(frame.time).as_unit(times.unit), method="nearest"
            )
            frame = frame.assign(time=times[nearest]).dissolve(
                by=["satellite", "instrument", "time"], as_index=False
            )
        frames.append(frame)
    footprints = concat(frames)
    if footprints.empty:
        return footprints
    return footprints.sort_values("time", kind="stable").reset_index(drop=True)
