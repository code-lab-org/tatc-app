"""
Schemas of design sweeps: the designs that combine the values of parameters of
satellites and constellations, each with its coverage, size, and cost.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

import math
from copy import deepcopy
from datetime import timedelta
from itertools import combinations, product
from typing import Annotated, Any, Dict, List, NamedTuple, Optional, Union

from pydantic import (
    BaseModel,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from tatc.schemas import ConicalInstrument, Point

from .. import limits
from ..analysis.metrics import ValueMetrics
from ..analysis.schemas import EventResponseOptions, PeriodRequest, check_listed
from ..generation.schemas import PointGenerator
from ..satellites import (
    SpaceSystem,
    SpaceSystemInput,
    expand_members,
    validate_views,
)
from ..sizing.schemas import MAX_YEARS, SizingOptions, check_design_life
from ..utils.schemas import CamelModel

MAX_PARAMETERS = 4
"""The most parameters of a sweep."""

SYSTEM_ADAPTER = TypeAdapter(SpaceSystemInput)
DURATION_ADAPTER = TypeAdapter(timedelta)

ParameterValue = Union[
    bool, int, Annotated[float, Field(allow_inf_nan=False)], Annotated[str, Field()]
]

Cost = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class SweepParameter(CamelModel):
    """
    A parameter of a satellite or constellation, and the values it takes.
    """

    system: int = Field(
        0,
        ge=0,
        description="Index (in `satellites`) of the satellite or constellation.",
    )
    # (`_` is not last in the pattern's sets, where the documentation would read
    # it as a link)
    path: Annotated[
        str, StringConstraints(pattern=r"^[a-z][a-z_0-9]*(\.([a-z][a-z_0-9]*|\d+))*$")
    ] = Field(
        ...,
        description="Path of the property in its schema, with the names of "
        "properties and the indices of lists.",
        examples=["orbit.mean_altitude", "instruments.0.field_of_regard"],
    )
    values: List[ParameterValue] = Field(
        ..., min_length=1, description="Values of the property (in SI units)."
    )

    @field_validator("values")
    @classmethod
    def validate_values(cls, values: List[ParameterValue]) -> List[ParameterValue]:
        """
        Validates the values differ.
        """
        if len(set(values)) < len(values):
            raise ValueError("The values of a parameter must differ.")
        return values

    @property
    def keys(self) -> List[Union[str, int]]:
        """
        The keys of its path: names of properties and indices of lists.
        """
        return [int(key) if key.isdigit() else key for key in self.path.split(".")]


class SweepCosts(CamelModel):
    """
    Costs of the satellites and constellations with swept parameters, in any
    currency (amounts of one year). TAT-C has no costs of its own: those not
    given are zero.
    """

    mission_years: float = Field(
        ...,
        gt=0,
        le=MAX_YEARS,
        description="Duration of operations (years) from the first launch. "
        "Satellites with a shorter design life are replaced at its end.",
        examples=[5],
    )
    development: Cost = Field(
        0, description="Development of each satellite or constellation's spacecraft."
    )
    development_per_kg: Cost = Field(
        0, description="Development for each kg of the dry mass of a spacecraft."
    )
    first_unit: Cost = Field(0, description="The first spacecraft built of each.")
    first_unit_per_kg: Cost = Field(
        0, description="The first spacecraft built, for each kg of its dry mass."
    )
    learning_rate: float = Field(
        1,
        gt=0,
        le=1,
        description="Cost of a unit relative to that of the unit built when half "
        "as many were (such as 0.9; 1 without learning).",
    )
    per_launch: Cost = Field(
        0, description="Each launch. Every orbit plane needs its own."
    )
    satellites_per_launch: Optional[int] = Field(
        None, ge=1, description="Most satellites of a launch (`null` for no limit)."
    )
    mass_per_launch: Optional[float] = Field(
        None,
        gt=0,
        allow_inf_nan=False,
        description="Most mass (kg) of a launch (`null` for no limit).",
    )
    launch_per_satellite: Cost = Field(0, description="Launch of each satellite.")
    launch_per_kg: Cost = Field(0, description="Launch of each kg of launch mass.")
    operations_per_year: Cost = Field(0, description="Each year of operations.")
    operations_per_satellite_year: Cost = Field(
        0, description="Each year of operations of each satellite."
    )

    @property
    def needs_dry_mass(self) -> bool:
        """
        Whether the costs depend on the dry mass of spacecraft.
        """
        return self.development_per_kg > 0 or self.first_unit_per_kg > 0

    @property
    def needs_launch_mass(self) -> bool:
        """
        Whether the costs depend on the launch mass of spacecraft.
        """
        return self.launch_per_kg > 0 or self.mass_per_launch is not None


class SweepDesign(NamedTuple):
    """
    A design of a sweep: a value of each parameter, and its satellites and
    constellations with the number of their satellites, or the problem with it.
    """

    values: List[ParameterValue]
    systems: List[SpaceSystem]
    satellites: int
    problem: Optional[str] = None


def _describe(exc: ValueError) -> str:
    """
    Describes why a design is not valid.
    """
    message = str(exc)
    if isinstance(exc, ValidationError):
        error = exc.errors(include_url=False)[0]
        # (without the tag of the type of the satellite or constellation)
        location = ".".join(str(part) for part in error["loc"][1:])
        message = error["msg"].removeprefix("Value error, ")
        if location:
            return f"{location}: {message}"
    return message[:1].upper() + message[1:]


def _get(data: Any, keys: List[Union[str, int]]) -> Any:
    """
    Gets a value nested in lists and dictionaries (`None` if it is of a property
    that is not set).

    Raises:
        LookupError: if it is missing.
    """
    for key in keys:
        if data is None:
            return None
        if isinstance(key, int) != isinstance(data, list):
            raise KeyError(key)
        if not isinstance(data, (dict, list)):
            raise KeyError(key)
        data = data[key]
    return data


def _set(data: Any, defaults: Any, keys: List[Union[str, int]], value: Any) -> None:
    """
    Sets a value nested in lists and dictionaries, adding those of properties
    that are not set: with their defaults (such as of `instruments`), if any, or
    else empty (such as `resources`).
    """
    for key in keys[:-1]:
        defaults = None if defaults is None else defaults[key]
        if isinstance(data, dict) and data.get(key) is None:
            data[key] = {} if defaults is None else deepcopy(defaults)
        data = data[key]
    data[keys[-1]] = value


def _check_cones(system: SpaceSystem) -> None:
    """
    Checks the cone of each conical instrument is within its field of regard,
    as it observes nothing otherwise.

    Raises:
        ValueError: if one is not.
    """
    for instrument in system.instruments:
        if (
            isinstance(instrument, ConicalInstrument)
            and 2 * instrument.cone_angle > instrument.field_of_regard
        ):
            raise ValueError(
                f"The cone of '{instrument.name}' of '{system.name}' is outside its "
                f"field of regard ({instrument.field_of_regard:g} degrees): leave "
                "the field of regard blank to derive it from the cone."
            )


def _is_same(value: Any, other: Any) -> bool:
    """
    Tests whether a property took a value: a number, or a duration in seconds
    (others may be written in several ways).
    """
    if isinstance(value, str) or other is None:
        return other is not None
    if isinstance(other, str):
        try:
            other = DURATION_ADAPTER.validate_python(other).total_seconds()
        except ValidationError:
            return True
    return math.isclose(value, other, rel_tol=1e-9, abs_tol=1e-12)


class SweepRequest(PeriodRequest):
    """
    User request to sweep the parameters of a design: to analyze the coverage,
    size, and cost of every combination of their values.
    """

    parameters: List[SweepParameter] = Field(
        ...,
        min_length=1,
        max_length=MAX_PARAMETERS,
        description="Parameters to vary. The sweep analyzes every combination of "
        "their values, in order (that of the last parameter varies fastest).",
    )
    points: Union[List[Point], PointGenerator] = Field(
        ..., description="Points from which to collect observations."
    )
    event_response: Optional[EventResponseOptions] = Field(
        None,
        description="Options to also assess the response to events: the time from "
        "the onset of an event at a point to its next observation (`null` to "
        "skip it).",
    )
    sizing: SizingOptions = Field(
        SizingOptions(),
        description="Options to size the spacecraft of the satellites and "
        "constellations with swept parameters.",
    )
    costs: Optional[SweepCosts] = Field(
        None,
        description="Costs of the satellites and constellations with swept "
        "parameters (`null` to skip them).",
    )

    # the satellites and constellations as given, without the properties that
    # TAT-C derives from others (which differ among designs)
    _given: List[Any] = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def keep_given(
        cls, data: Any, handler: ModelWrapValidatorHandler["SweepRequest"]
    ) -> "SweepRequest":
        """
        Keeps the satellites and constellations as given.
        """
        given = deepcopy(data.get("satellites")) if isinstance(data, dict) else None
        request = handler(data)
        if given is not None:
            request._given = list(given)  # pylint: disable=protected-access
        return request

    @model_validator(mode="after")
    def validate_instruments(self) -> "SweepRequest":
        """
        Validates every satellite and constellation has a view to analyze.
        """
        validate_views(self.satellites)
        return self

    @model_validator(mode="after")
    def validate_points(self) -> "SweepRequest":
        """
        Validates the number of listed points is within limits.
        """
        check_listed("points", self.points, limits.MAX_POINTS)
        return self

    @model_validator(mode="after")
    def validate_parameters(self) -> "SweepRequest":
        """
        Validates the parameters, and the number of designs.
        """
        self._check_overlaps()
        base = [system.model_dump(mode="json") for system in self.satellites]
        for parameter in self.parameters:
            self._check_parameter(parameter, base)
        # (the sizes and costs of a design are by name)
        names = [self.satellites[i].name for i in self.get_swept_systems()]
        for name in names:
            if names.count(name) > 1:
                raise ValueError(
                    f"'{name}' is the name of several satellites or constellations "
                    "with swept parameters: give each its own."
                )
        count = math.prod(len(p.values) for p in self.parameters)
        if count > limits.MAX_SWEEP_DESIGNS:
            raise ValueError(
                f"Too many designs: {count:,} combinations of values (at most "
                f"{limits.MAX_SWEEP_DESIGNS:,}). Sweep fewer values or parameters."
            )
        return self

    def _check_overlaps(self) -> None:
        """
        Checks no parameter is the same as, or part of, another.

        Raises:
            ValueError: if one is.
        """
        for pair in combinations(self.parameters, 2):
            whole, part = sorted(pair, key=lambda p: len(p.keys))
            if whole.system != part.system:
                continue
            if whole.keys == part.keys:
                raise ValueError("Each parameter may be swept once.")
            if whole.keys == part.keys[: len(whole.keys)]:
                raise ValueError(
                    f"'{part.path}' is part of '{whole.path}': sweep one of them."
                )

    def _check_parameter(self, parameter: SweepParameter, base: List[dict]) -> None:
        """
        Checks a parameter is a property of a satellite or constellation (with a
        single value), so that a misspelled one does not sweep nothing.

        Raises:
            ValueError: if it is not.
        """
        if parameter.system >= len(base):
            raise ValueError(
                f"Parameter '{parameter.path}' is of system {parameter.system}, but "
                f"there are {len(base)} (counted from 0)."
            )
        name = self.satellites[parameter.system].name
        keys = parameter.keys
        if keys == ["name"] or keys[-1] == "type":
            raise ValueError(f"'{parameter.path}' cannot be swept.")
        try:
            value = _get(base[parameter.system], keys)
        except LookupError as exc:
            raise ValueError(f"'{name}' has no property '{parameter.path}'.") from exc
        if isinstance(value, (dict, list)):
            raise ValueError(
                f"'{parameter.path}' of '{name}' has several values: sweep one of "
                "its properties."
            )

    def _build_design(self, values: List[ParameterValue]) -> SweepDesign:
        """
        Builds a design from the values of the parameters.
        """
        swept: Dict[int, dict] = {}
        for parameter, value in zip(self.parameters, values):
            index = parameter.system
            defaults = self.satellites[index].model_dump(mode="json")
            if index not in swept:
                given = self._given[index] if self._given else None
                # (a copy, as the values of other designs differ)
                swept[index] = deepcopy(given) if isinstance(given, dict) else defaults
            _set(swept[index], defaults, parameter.keys, value)
        try:
            systems = [
                (
                    check_design_life(SYSTEM_ADAPTER.validate_python(swept[i]))
                    if i in swept
                    else system
                )
                for i, system in enumerate(self.satellites)
            ]
            for i in swept:
                _check_cones(systems[i])
            for parameter, value in zip(self.parameters, values):
                system = systems[parameter.system]
                try:
                    actual = _get(system.model_dump(mode="json"), parameter.keys)
                except LookupError as exc:
                    # (of a property that was not set)
                    raise ValueError(
                        f"'{system.name}' has no property '{parameter.path}'."
                    ) from exc
                if not _is_same(value, actual):
                    raise ValueError(
                        f"'{parameter.path}' of '{system.name}' is {actual}, not "
                        f"{value}: other properties set it."
                    )
            satellites = len(expand_members(systems))
        except ValueError as exc:
            return SweepDesign(values, [], 0, _describe(exc))
        return SweepDesign(values, systems, satellites)

    def build_designs(self) -> List[SweepDesign]:
        """
        Builds the designs of the sweep. One that is not valid (such as with more
        orbit planes than satellites) has its problem, but at least one must be
        valid. (Many large designs take seconds, so the endpoint builds them,
        rather than the validation of the request, which holds up the server.)

        Raises:
            ValueError: if no design is valid.

        Returns:
            List[SweepDesign]: The designs, in order.
        """
        designs = [
            self._build_design(list(values))
            for values in product(*(p.values for p in self.parameters))
        ]
        if all(design.problem for design in designs):
            raise ValueError(
                f"No design of the sweep is valid. The first: {designs[0].problem}"
            )
        return designs

    def get_swept_systems(self) -> List[int]:
        """
        Gets the indices of the satellites and constellations with swept
        parameters, which are those sized and priced.

        Returns:
            List[int]: The indices, in order.
        """
        return sorted({parameter.system for parameter in self.parameters})


class DesignCost(BaseModel):
    """
    Cost of the satellites and constellations of a design with swept parameters.
    """

    total: float = Field(..., description="Total cost.")
    development: float = Field(..., description="Development of spacecraft.")
    production: float = Field(..., description="Production of spacecraft.")
    launch: float = Field(..., description="Launches.")
    operations: float = Field(..., description="Operations.")
    units: int = Field(
        ..., description="Number of spacecraft built, including replacements."
    )
    launches: int = Field(..., description="Number of launches.")


class DesignSize(BaseModel):
    """
    Size of the satellites and constellations of a design with swept parameters.
    """

    planes: int = Field(
        ...,
        description="Number of orbit planes. The satellites of a train or a mutual "
        "orbiting group count as one, as they fly together.",
    )
    dry_mass: Optional[float] = Field(
        None, description="Dry mass (kg) of all satellites, if known."
    )
    launch_mass: Optional[float] = Field(
        None, description="Launch mass (kg) of all satellites, if known."
    )
    violations: Dict[str, List[str]] = Field(
        {},
        description="Constraints that the spacecraft of each satellite or "
        "constellation (by name) violate (see `SpacecraftSize`).",
    )
    notes: List[str] = Field(
        [], description="Why spacecraft are not sized, or the design not priced."
    )
    cost: Optional[DesignCost] = Field(
        None, description="Cost, if requested and all it needs is known."
    )


class DesignResult(BaseModel):
    """
    Results of a design of a sweep.
    """

    values: List[ParameterValue] = Field(
        ..., description="Value of each parameter of the sweep."
    )
    satellites: Optional[int] = Field(
        None, description="Number of satellites, with those not swept."
    )
    metrics: Optional[ValueMetrics] = Field(
        None, description="Coverage of the region by all satellites."
    )
    size: Optional[DesignSize] = Field(
        None, description="Size and cost of the swept satellites."
    )
    problem: Optional[str] = Field(
        None, description="Why the design has no results, if it is not valid."
    )


class SweptParameter(BaseModel):
    """
    A parameter of the results of a sweep.
    """

    system: str = Field(..., description="Name of the satellite or constellation.")
    path: str = Field(..., description="Path of the property in its schema.")


class SweepSummary(BaseModel):
    """
    The designs of a sweep.
    """

    parameters: List[SweptParameter] = Field(..., description="Swept parameters.")
    designs: List[DesignResult] = Field(..., description="Designs, in order.")
    points: int = Field(..., description="Number of points analyzed.")


class SweepResult(BaseModel):
    """
    Response to provide the results of a design sweep.
    """

    summary: SweepSummary = Field(..., description="The designs of the sweep.")
    tatc_version: Optional[str] = Field(
        None,
        description="Version of the TAT-C library of the worker that gave the "
        "results (null if not recorded).",
    )
