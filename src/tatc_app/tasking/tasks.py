"""
Task specifications for tasking analyses.

Each parallel task finds when one satellite can point at each requested target,
and its contacts with ground stations. The combining task schedules the images of
all satellites, as they share the requests, and any schedules without each member
of the design, to measure its value.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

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

from ..analysis.schemas import ValuedMember
from ..analysis.summary import (
    MemberKind,
    MemberValueSummary,
    ValueMetrics,
    seconds,
    summarize_values,
)
from ..analysis.tasks import combine_animation, deserialize_members, tag, untag
from ..analysis.timeline import build_timeline
from ..analysis.value import build_member_value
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
    frame = read_requests(requests)
    if contacts is not None and contacts.empty:
        # it receives no request (and the library takes no empty uplinks)
        frame, uplinks = frame.iloc[:0], None
    else:
        uplinks = contacts
    opportunities = collect_imaging_opportunities(
        imager,
        frame,
        *period,
        instrument_index=None,
        uplinks=uplinks,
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


@dataclass
class TaskingScheduler:
    """
    Schedules the images of requests by any of the satellites and ground stations
    of a design.
    """

    requests: gpd.GeoDataFrame
    """The requests (see `read_requests`)."""
    period: Tuple[datetime, datetime]
    """The start and end of the analysis."""
    options: Dict[str, Any]
    """The options of `tatc.analysis.schedule_tasks`."""
    command_delay: timedelta
    """The time from the onset of a request until it may be sent."""

    @property
    def onsets(self) -> pd.Series:
        """
        The times from which requests wait: a request may begin before the
        period, but nothing is analyzed until then.
        """
        opens = pd.Timestamp(self.period[0]).tz_convert("UTC")
        return self.requests["onset"].fillna(opens).clip(lower=opens)

    def delay(
        self, opportunities: gpd.GeoDataFrame, contacts: gpd.GeoDataFrame
    ) -> gpd.GeoDataFrame:
        """
        Delays opportunities until satellites receive the requests, by fewer
        contacts than those with which they were collected (so none begins
        earlier), leaving out those that end before.
        """
        if opportunities.empty or contacts.empty:
            return opportunities.iloc[:0]
        commanded = compute_command_times(
            opportunities["satellite"].to_numpy(),
            self.onsets.loc[opportunities["request"]].array,
            contacts,
            delay=self.command_delay,
        )
        # (never, if `NaT`)
        start = np.maximum(opportunities["start"].array, commanded.array)
        delayed = opportunities.assign(start=start)
        return delayed[delayed["start"] < delayed["end"]]

    def schedule(
        self,
        members: List[Satellite],
        opportunities: gpd.GeoDataFrame,
        contacts: Optional[gpd.GeoDataFrame],
    ) -> Tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, TaskingSummary]:
        """
        Schedules images.

        Args:
            members (List[tatc.schemas.Satellite]): The satellites.
            opportunities (geopandas.GeoDataFrame): Their opportunities.
            contacts (Optional[geopandas.GeoDataFrame]): Their contacts with
                ground stations, by which they receive requests and deliver
                images, or `None` if not analyzed.

        Returns:
            Tuple[geopandas.GeoDataFrame, geopandas.GeoDataFrame, TaskingSummary]:
                The requests, with the number of `opportunities` and `status` of
                each, the images, and their summary.
        """
        images = schedule_tasks(
            members,
            self.requests,
            *self.period,
            opportunities=opportunities,
            instrument_index=None,
            **self.options,
        ).observations
        onsets = self.onsets
        if contacts is not None:
            images = _deliver(images, contacts, onsets, self.command_delay)
        index = self.requests.index
        counts = opportunities["request"].value_counts()
        counts = counts.reindex(index, fill_value=0).astype(int)
        requests = self.requests.assign(
            onset=onsets,
            opportunities=counts,
            status=np.where(
                index.isin(images["request"]),
                RequestStatus.imaged.value,
                np.where(
                    counts > 0,
                    RequestStatus.crowded.value,
                    RequestStatus.unreachable.value,
                ),
            ),
        )
        summary = summarize_tasking(
            requests,
            images,
            opportunities,
            members,
            (self.period[1] - self.period[0]).total_seconds(),
        )
        return requests, images, summary


def _get_metrics(summary: TaskingSummary) -> ValueMetrics:
    """
    Gets the metrics of a schedule by which to measure the value of members.
    """
    count = summary.requests
    return ValueMetrics(
        priority_share=summary.priority_share,
        imaged=summary.completion,
        delivered=None if summary.delivered is None else summary.delivered / count,
        reachable=summary.reachable / count,
        wait=summary.wait and summary.wait.mean,
        response=summary.response and summary.response.mean,
    )


def value_members(  # pylint: disable=too-many-arguments
    scheduler: TaskingScheduler,
    design: TaskingSummary,
    valued: List[ValuedMember],
    members: List[Satellite],
    opportunities: gpd.GeoDataFrame,
    contacts: Optional[gpd.GeoDataFrame],
) -> MemberValueSummary:
    """
    Measures the value of members of a design, by scheduling the images of the
    others without each.

    Args:
        scheduler (TaskingScheduler): The scheduler.
        design (TaskingSummary): The summary of the schedule with every member.
        valued (List[ValuedMember]): The members whose value to measure.
        members (List[tatc.schemas.Satellite]): The satellites.
        opportunities (geopandas.GeoDataFrame): Their opportunities.
        contacts (Optional[geopandas.GeoDataFrame]): Their contacts with ground
            stations, if any.

    Returns:
        MemberValueSummary: The value of each member.
    """
    metrics = [_get_metrics(design)]
    for member in valued:
        if member.kind == MemberKind.ground_station:
            left = contacts[contacts["ground_station"] != member.name]
            inputs = members, scheduler.delay(opportunities, left), left
        else:
            inputs = (
                [other for other in members if other.name not in member.satellites],
                opportunities[~opportunities["satellite"].isin(member.satellites)],
                contacts,
            )
        metrics.append(_get_metrics(scheduler.schedule(*inputs)[-1]))
    return build_member_value(metrics, valued)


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
    valued: Optional[List[dict]] = None,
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
        valued (Optional[List[dict]]): JSON serialized `ValuedMember` objects
            whose value to measure, or `None`.

    Returns:
        str: JSON serialized `TaskingAnalysisResult`.
    """
    animation = combine_animation(results, start, colors)
    period = (animation.epoch, datetime.fromisoformat(end))
    members = deserialize_members(satellites)
    opportunities = concat(
        from_geojson(data, datetimes=WINDOW_TIMES, columns=OPPORTUNITY_COLUMNS)
        for data in untag(results, "opportunity")
    )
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
    scheduler = TaskingScheduler(
        read_requests(requests),
        period,
        {
            "agility": Agility.model_validate_json(agility),
            "dwell": timedelta(seconds=dwell),
            "order": order,
            "max_images_per_orbit": max_images_per_orbit,
        },
        timedelta(seconds=command_delay),
    )
    frame, images, summary = scheduler.schedule(members, opportunities, contacts)
    if valued is not None:
        summary.member_value = value_members(
            scheduler,
            summary,
            [ValuedMember.model_validate(member) for member in valued],
            members,
            opportunities,
            contacts,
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
            summary=summary,
            tracks=animation.tracks,
            colors=animation.colors,
            tatc_version=animation.tatc_version,
        )
    )
