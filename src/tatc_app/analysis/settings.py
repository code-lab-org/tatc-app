"""
Settings of analyses that the server passes to tasks: what they need of a request,
serialized as JSON once (see `AnalysisSettings.dump`), which each task validates.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from pydantic import AwareDatetime, BaseModel

from .metrics import Weighting
from .schemas import AnalysisRequest, EventResponseOptions, PointsCellsAnalysisRequest
from .summary import get_weighting
from .value import ValueSettings


class AnalysisSettings(BaseModel):
    """
    Settings of any analysis.
    """

    start: AwareDatetime
    end: AwareDatetime
    # display colors by member satellite name
    member_colors: Dict[str, str] = {}

    @property
    def period(self) -> Tuple[datetime, datetime]:
        """
        The start (the reference time of results) and end of the analysis period.
        """
        return self.start, self.end

    @classmethod
    def dump(cls, request: AnalysisRequest, **given: Any) -> dict:
        """
        Serializes the settings of a request.

        Args:
            request (AnalysisRequest): The request, whose fields give the settings
                of the same names.
            given (Any): Other settings, or to replace those of the request.

        Returns:
            dict: The JSON serialized settings.
        """
        given.setdefault("member_colors", request.get_member_colors())
        shared = (set(cls.model_fields) & set(type(request).model_fields)) - set(given)
        return cls(
            **{name: getattr(request, name) for name in shared}, **given
        ).model_dump(mode="json")


class PointsSettings(AnalysisSettings):
    """
    Settings of an analysis of points and cells.
    """

    # the weighting of points in the summary
    weighting: Weighting
    event_response: Optional[EventResponseOptions] = None
    # to measure the value of members, if requested
    value: Optional[ValueSettings] = None

    @classmethod
    def dump(cls, request: PointsCellsAnalysisRequest, **given: Any) -> dict:
        weighting = get_weighting(request.points)
        value = None
        if request.member_value is not None:
            value = ValueSettings(
                members=request.get_valued_members(),
                weighting=weighting,
                event_response=request.event_response,
            )
        return super().dump(
            request, **{"weighting": weighting, "value": value, **given}
        )
