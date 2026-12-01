"""Immutable biological definitions for the bounded authoring adapters."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from types import MappingProxyType

from ..bioir import InitialCount, ParameterAssignment, Quantity
from ._equations import HillRepressed, LinearWithDecay, Params, Symbol, _Expression
from ._equations import PortRef as PortRef


def _freeze_metadata(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {key: _freeze_metadata(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_metadata(item) for item in value)
    if value is None or type(value) in (str, bool, int, float):
        return value
    raise TypeError("genome_metadata requires JSON-like values")


@dataclass(frozen=True, slots=True)
class PortSpec:
    id: str
    _: KW_ONLY
    kind: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstitutiveProduction:
    parameter_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FirstOrderDecay:
    parameter_id: str


@dataclass(frozen=True, slots=True)
class Function:
    id: str
    _: KW_ONLY
    model: ConstitutiveProduction | FirstOrderDecay | None = None
    inputs: Sequence[PortRef] = ()
    outputs: Sequence[PortRef] = ()
    equation: HillRepressed | LinearWithDecay | Symbol | _Expression | None = None
    params: Params | None = None

    def __post_init__(self) -> None:
        if (self.model is None) == (self.equation is None):
            raise ValueError("Function requires exactly one of model or equation")
        if self.equation is not None:
            if type(self.params) is not Params or self.inputs or self.outputs:
                raise ValueError("equation functions require Params for all bindings")
        elif self.params is not None:
            raise ValueError("model functions use inputs and outputs for port bindings")
        object.__setattr__(self, "inputs", tuple(self.inputs))
        object.__setattr__(self, "outputs", tuple(self.outputs))


@dataclass(frozen=True, slots=True)
class MolecularComponent:
    id: str
    _: KW_ONLY
    compartment: str
    ports: Sequence[PortSpec]
    functions: Sequence[Function] = ()
    initial_count: Quantity | None = None
    role: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ports", tuple(self.ports))
        object.__setattr__(self, "functions", tuple(self.functions))


@dataclass(frozen=True, slots=True)
class GeneticNetwork:
    id: str
    _: KW_ONLY
    components: Sequence[MolecularComponent] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "components", tuple(self.components))


@dataclass(frozen=True, slots=True, kw_only=True)
class NoGrowth:
    """Explicit fixed-volume, no-growth declaration."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Metabolism:
    growth_law: NoGrowth
    expression_capacity: Quantity | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Chassis:
    name: str
    cell_volume: Quantity
    metabolism: Metabolism
    mass_per_cell: Quantity | None = None


@dataclass(frozen=True, slots=True)
class Strain:
    id: str
    _: KW_ONLY
    genetic_network: GeneticNetwork
    chassis: Chassis
    genome_metadata: Mapping[str, object] | None = None
    permeability: object | None = None
    removal_rate: Quantity | None = None
    role: str | None = None

    def __post_init__(self) -> None:
        if self.genome_metadata is not None:
            object.__setattr__(
                self, "genome_metadata", _freeze_metadata(self.genome_metadata)
            )

    def port(self, component_id: str, port_id: str = "amount") -> PortRef:
        return PortRef(self.id, component_id, port_id)


def _require_fixed_strain(strain: Strain, profile: str) -> None:
    chassis = strain.chassis
    if type(chassis.metabolism.growth_law) is not NoGrowth:
        raise ValueError(f"{profile} requires NoGrowth()")
    for name, value in (
        ("expression_capacity", chassis.metabolism.expression_capacity),
        ("mass_per_cell", chassis.mass_per_cell),
        ("permeability", strain.permeability),
        ("removal_rate", strain.removal_rate),
    ):
        if value is not None:
            raise ValueError(f"{profile} does not support {name}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Conditions:
    parameter_assignments: Sequence[ParameterAssignment] = ()
    intracellular: Sequence[InitialCount] = ()
    extracellular: Sequence[object] = ()
    compartment_totals: Sequence[object] = ()
    populations: Sequence[object] = ()
    biomass: Quantity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "parameter_assignments", tuple(self.parameter_assignments)
        )
        object.__setattr__(self, "intracellular", tuple(self.intracellular))
        object.__setattr__(self, "extracellular", tuple(self.extracellular))
        object.__setattr__(self, "compartment_totals", tuple(self.compartment_totals))
        object.__setattr__(self, "populations", tuple(self.populations))


@dataclass(frozen=True, slots=True, kw_only=True)
class Sample:
    """One M0 strain and its scenario; the sample ID is the Experiment ID."""

    id: str
    strain: Strain
    conditions: Conditions
    profile: str
    design_id: str
    design_revision: int
    experiment_revision: int = 1
    interventions: Sequence[object] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "interventions", tuple(self.interventions))

    @classmethod
    def from_strain(
        cls,
        id: str,
        strain: Strain,
        conditions: Conditions,
        *,
        profile: str,
        design_id: str,
        design_revision: int,
        experiment_revision: int = 1,
    ) -> Sample:
        return cls(
            id=id,
            strain=strain,
            conditions=conditions,
            profile=profile,
            design_id=design_id,
            design_revision=design_revision,
            experiment_revision=experiment_revision,
        )


@dataclass(frozen=True, slots=True)
class Observation:
    id: str
    _: KW_ONLY
    target: PortRef
