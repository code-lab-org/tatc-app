"""
Task specifications for tasking analyses.

Each parallel task finds when one satellite can point at each requested target,
and its contacts with ground stations. The combining task schedules the images of
all satellites, as they share the requests.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from tatc.analysis import (
    collect_downlinks,
    collect_imaging_opportunities,
    compute_command_times,
    compute_latencies,
    schedule_tasks,
)
from tatc.schemas import Agility, GroundStation, Satellite

from ..analysis.summary import seconds, summarize_values
from ..analysis.tasks import combine_animation, deserialize_members, tag, untag
from ..analysis.timeline import build_timeline
from ..utils.serialization import concat, from_geojson, to_geojson, to_response_json
from ..worker import app
from .schemas import (
    Image,
    PrioritySummary,
    RequestStatus,
    SatelliteTasks,
    TaskingAnalysisResult,
    TaskingSummary,
)

REQUEST_TIMES = ("onset", "expires")
WINDOW_TIMES = ("start", "end")
CONTACT_TIMES = ("start", "epoch", "end")

OPPORTUNITY_COLUMNS = [
    "request",
    "target_hash",
    "satellite",
    "start",
    "end",
    "geometry",
]


def read_requests(requests: str) -> gpd.GeoDataFrame:
    """
    Deserializes requests (see `router.resolve_requests`), labeled by index.
    """
    return from_geojson(requests, datetimes=REQUEST_TIMES, timedeltas=["dwell"])


@app.task
def collect_opportunities_task(  # pylint: disable=too-many-arguments
    requests: str,
    satellite: str,
    stations: List[str],
    start: str,
    end: str,
    command_delay: float,
) -> list:
    """
    Task to collect the opportunities of a satellite to image requested targets,
    and its contacts with ground stations.

    Args:
        requests (str): GeoJSON serialized requests.
        satellite (str): JSON serialized :class:`tatc.schemas.Satellite` object.
        stations (List[str]): JSON serialized :class:`tatc.schemas.GroundStation`
            objects, by which it receives requests, or none if it knows of them.
        start (str): ISO 8601 serialized start time.
        end (str): ISO 8601 serialized end time.
        command_delay (float): Time (seconds) from the onset of a request until
            it may be sent.

    Returns:
        list: Tagged GeoJSON serialized opportunities (`opportunity`) and, with
            ground stations, contacts (`contact`).
    """
    imager = Satellite.model_validate_json(satellite)
    period = (datetime.fromisoformat(start), datetime.fromisoformat(end))
    contacts = None
    if stations:
        contacts = collect_downlinks(
            [GroundStation.model_validate_json(station) for station in stations],
            imager,
            *period,
        )
    opportunities = collect_imaging_opportunities(
        imager,
        read_requests(requests),
        *period,
        instrument_index=None,
        uplinks=contacts,
        command_delay=timedelta(seconds=command_delay),
    )
    results = [tag("opportunity", to_geojson(opportunities))]
    if contacts is not None:
        results.append(tag("contact", to_geojson(contacts)))
    return results


def _deliver(
    images: gpd.GeoDataFrame,
    contacts: gpd.GeoDataFrame,
    onsets: pd.Series,
    command_delay: timedelta,
) -> gpd.GeoDataFrame:
    """
    Adds the times that satellites are commanded to take images (`commanded`), and
    that ground stations receive them (`delivered`, `NaT` if none does).
    """
    if images.empty:
        none = pd.Series(dtype="datetime64[ns, UTC]")
        return images.assign(commanded=none, delivered=none)
    commanded = compute_command_times(
        images["satellite"].to_numpy(),
        onsets.loc[images["request"]].array,
        contacts,
        delay=command_delay,
    )
    latencies = compute_latencies(images, contacts, keep=["request"])
    delivered = pd.Series(
        pd.to_datetime(latencies["downlinked"], utc=True).array,
        index=latencies["request"].to_numpy(),
    )
    return images.assign(
        commanded=commanded.array,
        delivered=delivered.reindex(images["request"]).array,
    )


def _summarize_satellites(
    members: List[Satellite], opportunities: pd.DataFrame, images: pd.DataFrame
) -> List[SatelliteTasks]:
    """
    Summarizes the work of each satellite.
    """
    summaries = []
    for member in members:
        own = images[images["satellite"] == member.name]
        summaries.append(
            SatelliteTasks(
                satellite=member.name,
                opportunities=int((opportunities["satellite"] == member.name).sum()),
                images=len(own),
                imaging_time=float(seconds(own["end"] - own["start"]).sum()),
                slew_time=float(seconds(own["slew_time"]).sum()),
                slew_angle=float(own["slew_angle"].mean()) if len(own) else None,
                off_nadir=float(own["off_nadir"].mean()) if len(own) else None,
            )
        )
    return summaries


def summarize_tasking(
    requests: gpd.GeoDataFrame,
    images: gpd.GeoDataFrame,
    opportunities: pd.DataFrame,
    members: List[Satellite],
    duration: float,
) -> TaskingSummary:
    """
    Summarizes a schedule of images.

    Args:
        requests (geopandas.GeoDataFrame): The requests, with their `onset`,
            `priority`, and `status`.
        images (geopandas.GeoDataFrame): The images.
        opportunities (pandas.DataFrame): The opportunities to image requests.
        members (List[tatc.schemas.Satellite]): The satellites.
        duration (float): The analysis period (seconds).

    Returns:
        TaskingSummary: The summary.
    """
    onsets = pd.Series(
        requests["onset"].loc[images["request"]].array, index=images.index
    )
    waits = pd.Series(np.nan, index=requests.index)
    waits.loc[images["request"].to_numpy(int)] = seconds(images["end"] - onsets)
    equal = np.ones(len(requests))
    wait, histogram = summarize_values(waits.to_numpy(), equal)
    delivered, response = None, None
    if "delivered" in images:
        times = seconds(images["delivered"] - onsets)
        delivered = int(np.isfinite(times).sum())
        response, _ = summarize_values(times, np.ones(len(times)))
    imaged = requests["status"] == RequestStatus.imaged.value
    reachable = requests["status"] != RequestStatus.unreachable.value
    priorities = []
    for priority in sorted(requests["priority"].unique(), reverse=True):
        same = requests["priority"] == priority
        mean = waits[same].mean()
        priorities.append(
            PrioritySummary(
                priority=priority,
                requests=int(same.sum()),
                reachable=int((same & reachable).sum()),
                imaged=int((same & imaged).sum()),
                wait=None if np.isnan(mean) else float(mean),
            )
        )
    return TaskingSummary(
        requests=len(requests),
        reachable=int(reachable.sum()),
        imaged=int(imaged.sum()),
        completion=float(imaged.mean()),
        priority_share=float(
            requests.loc[imaged, "priority"].sum() / requests["priority"].sum()
        ),
        delivered=delivered,
        wait=wait,
        wait_histogram=histogram,
        response=response,
        slew_time=float(seconds(images["slew_time"]).mean()) if len(images) else None,
        priorities=priorities,
        satellites=_summarize_satellites(members, opportunities, images),
        duration=duration,
    )


def _to_images(images: gpd.GeoDataFrame) -> List[Image]:
    """
    Gets the images of a schedule.
    """
    frame = pd.DataFrame(images.drop(columns="geometry")).rename(
        columns={"platform_alt": "elevation"}
    )
    frame["slew_time"] = seconds(frame["slew_time"])
    columns = [column for column in Image.model_fields if column in frame]
    return [
        Image(**{key: None if pd.isna(value) else value for key, value in row.items()})
        for row in frame[columns].to_dict("records")
    ]


@app.task
def schedule_tasks_task(  # pylint: disable=too-many-arguments,too-many-locals
    results: list,
    requests: str,
    satellites: List[str],
    start: str,
    end: str,
    agility: str,
    dwell: float,
    order: str,
    max_images_per_orbit: Optional[int],
    stations: List[str],
    command_delay: float,
    colors: Dict[str, str],
) -> str:
    """
    Task to schedule the images of requested targets by satellites, from their
    opportunities.

    Args:
        results (list): Tagged results of parallel tasks.
        requests (str): GeoJSON serialized requests.
        satellites (List[str]): JSON serialized :class:`tatc.schemas.Satellite`
            objects.
        start (str): ISO 8601 serialized start time (reference time).
        end (str): ISO 8601 serialized end time.
        agility (str): JSON serialized :class:`tatc.schemas.Agility` object.
        dwell (float): Time (seconds) to image a target.
        order (str): The order in which to schedule requests.
        max_images_per_orbit (Optional[int]): The most images of each satellite
            in each orbit, or `None` for no limit.
        stations (List[str]): JSON serialized :class:`tatc.schemas.GroundStation`
            objects by which satellites receive requests and deliver images.
        command_delay (float): Time (seconds) from the onset of a request until
            it may be sent.
        colors (Dict[str, str]): Display colors by member satellite name.

    Returns:
        str: JSON serialized `TaskingAnalysisResult`.
    """
    animation = combine_animation(results, start, colors)
    period = (animation.epoch, datetime.fromisoformat(end))
    members = deserialize_members(satellites)
    frame = read_requests(requests)
    opportunities = concat(
        from_geojson(data, datetimes=WINDOW_TIMES, columns=OPPORTUNITY_COLUMNS)
        for data in untag(results, "opportunity")
    )
    images = schedule_tasks(
        members,
        frame,
        *period,
        Agility.model_validate_json(agility),
        dwell=timedelta(seconds=dwell),
        order=order,
        max_images_per_orbit=max_images_per_orbit,
        opportunities=opportunities,
        instrument_index=None,
    ).observations
    # (a request may begin before the period, but nothing is analyzed until then)
    opens = pd.Timestamp(animation.epoch).tz_convert("UTC")
    frame["onset"] = frame["onset"].fillna(opens).clip(lower=opens)
    receivers = [GroundStation.model_validate_json(station) for station in stations]
    contacts = None
    if receivers:
        contacts = concat(
            from_geojson(
                data,
                datetimes=CONTACT_TIMES,
                columns=["ground_station", "satellite", *CONTACT_TIMES],
            )
            for data in untag(results, "contact")
        )
        images = _deliver(
            images, contacts, frame["onset"], timedelta(seconds=command_delay)
        )
    counts = opportunities["request"].value_counts()
    frame["opportunities"] = counts.reindex(frame.index, fill_value=0).astype(int)
    frame["status"] = np.where(
        frame.index.isin(images["request"]),
        RequestStatus.imaged.value,
        np.where(
            frame["opportunities"] > 0,
            RequestStatus.crowded.value,
            RequestStatus.unreachable.value,
        ),
    )
    labels = [str(request) for request in frame.index]

    def build(events: pd.DataFrame):
        return build_timeline(
            events.assign(request=events["request"].astype(str)),
            animation.epoch,
            labels,
            animation.members,
            "request",
        )

    return to_response_json(
        TaskingAnalysisResult(
            requests=json.loads(
                to_geojson(
                    frame.drop(columns="dwell", errors="ignore").assign(
                        request=frame.index
                    )
                )
            ),
            images=_to_images(images),
            timeline=build(images),
            opportunities=build(opportunities),
            stations=receivers,
            contacts=(
                None
                if contacts is None
                else build_timeline(
                    contacts,
                    animation.epoch,
                    [station.name for station in receivers],
                    animation.members,
                    "ground_station",
                )
            ),
            summary=summarize_tasking(
                frame,
                images,
                opportunities,
                members,
                (period[1] - period[0]).total_seconds(),
            ),
            tracks=animation.tracks,
            colors=animation.colors,
            tatc_version=animation.tatc_version,
        )
    )
