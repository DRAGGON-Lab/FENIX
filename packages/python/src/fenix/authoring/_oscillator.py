"""Typed authoring for the two closed P10 repressilator templates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import KW_ONLY, asdict, dataclass
from typing import Any, Literal

from .. import oscillators
from ..bioir import Quantity
from ._definitions import (
    MolecularComponent,
    Observation,
    PortRef,
    Strain,
    _require_fixed_strain,
)

OscillatorProfile = Literal[
    "repressilator.single_cell.v1", "repressilator.three_strain.v1"
]


@dataclass(frozen=True, slots=True)
class OscillatorParameter:
    id: str
    _: KW_ONLY
    role: str
    unit: str
    basis: str


@dataclass(frozen=True, slots=True, kw_only=True)
class GateParameters:
    """IDs of the seven declared parameters used by a P10 NOT gate."""

    basal: str
    induced: str
    mrna_decay: str
    translation: str
    protein_decay: str
    threshold: str
    hill_n: str


@dataclass(frozen=True, slots=True)
class NotGate:
    id: str
    _: KW_ONLY
    role: str
    transcript: PortRef
    protein: PortRef
    sensor: PortRef
    parameters: GateParameters


@dataclass(frozen=True, slots=True)
class SignalSynthesis:
    id: str
    _: KW_ONLY
    catalyst: PortRef
    target: PortRef
    rate: str


@dataclass(frozen=True, slots=True)
class SignalLoss:
    id: str
    _: KW_ONLY
    target: PortRef
    rate: str


@dataclass(frozen=True, slots=True)
class SignalTransport:
    id: str
    _: KW_ONLY
    source: PortRef
    target: PortRef
    rate: str


@dataclass(frozen=True, slots=True)
class Medium:
    id: str
    _: KW_ONLY
    volume: Quantity
    pools: Sequence[MolecularComponent]

    def __post_init__(self) -> None:
        object.__setattr__(self, "pools", tuple(self.pools))

    def port(self, component_id: str, port_id: str = "amount") -> PortRef:
        return PortRef(self.id, component_id, port_id)


@dataclass(frozen=True, slots=True)
class ParameterValue:
    parameter: str
    _: KW_ONLY
    value: int | float
    unit: str


@dataclass(frozen=True, slots=True)
class MolecularCount:
    target: PortRef
    _: KW_ONLY
    quantity: Quantity


@dataclass(frozen=True, slots=True)
class Population:
    owner: str
    _: KW_ONLY
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class OscillatorConditions:
    parameters: Sequence[ParameterValue]
    initial_counts: Sequence[MolecularCount]
    populations: Sequence[Population] = ()

    def __post_init__(self) -> None:
        for name in ("parameters", "initial_counts", "populations"):
            object.__setattr__(self, name, tuple(getattr(self, name)))


@dataclass(frozen=True, slots=True, kw_only=True)
class OscillatorSample:
    """Explicit biological topology and conditions for one P10 ODE experiment."""

    id: str
    profile: OscillatorProfile
    design_id: str
    design_revision: int
    strains: Sequence[Strain]
    parameters: Sequence[OscillatorParameter]
    gates: Sequence[NotGate]
    conditions: OscillatorConditions
    experiment_revision: int = 1
    medium: Medium | None = None
    synthesis: Sequence[SignalSynthesis] = ()
    losses: Sequence[SignalLoss] = ()
    transport: Sequence[SignalTransport] = ()

    def __post_init__(self) -> None:
        for name in (
            "strains",
            "parameters",
            "gates",
            "synthesis",
            "losses",
            "transport",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))


def _endpoint(ref: PortRef) -> dict[str, str]:
    if type(ref) is not PortRef:
        raise TypeError("expected an owner-scoped PortRef")
    return {"owner": ref.owner_id, "species": ref.component_id, "port": ref.port_id}


def _quantity(quantity: Quantity) -> dict[str, int | float | str]:
    if type(quantity) is not Quantity:
        raise TypeError("expected a native Quantity")
    return {"value": quantity.value, "unit": quantity.unit}


def _owner(
    id: str,
    role: str | None,
    volume: Quantity,
    components: Sequence[MolecularComponent],
) -> dict[str, Any]:
    species = []
    for component in components:
        if component.compartment != id:
            raise ValueError(f"{component.id!r} must be in its declared owner {id!r}")
        if component.functions:
            raise ValueError(
                "P10 functions must be declared as gates, synthesis, losses or transport"
            )
        species.append(
            {
                "id": component.id,
                "role": component.role,
                "ports": [asdict(port) for port in component.ports],
            }
        )
    return {"id": id, "role": role, "volume": _quantity(volume), "species": species}


def commit_design(sample: OscillatorSample) -> oscillators.Design:
    owners = []
    for strain in sample.strains:
        _require_fixed_strain(strain, "P10")
        owners.append(
            _owner(
                strain.id,
                strain.role,
                strain.chassis.cell_volume,
                strain.genetic_network.components,
            )
        )
    if sample.medium is not None:
        medium = sample.medium
        owners.append(_owner(medium.id, "medium", medium.volume, medium.pools))

    return oscillators.Design.from_content(
        {
            "kind": "Design",
            "schema_version": "0.3.0",
            "id": sample.design_id,
            "revision": sample.design_revision,
            "template": sample.profile,
            "owners": owners,
            "parameters": [asdict(parameter) for parameter in sample.parameters],
            "gates": [
                {
                    "id": gate.id,
                    "role": gate.role,
                    "transcript": _endpoint(gate.transcript),
                    "protein": _endpoint(gate.protein),
                    "sensor": _endpoint(gate.sensor),
                    "parameters": asdict(gate.parameters),
                }
                for gate in sample.gates
            ],
            "signal_synthesis": [
                {
                    "id": row.id,
                    "catalyst": _endpoint(row.catalyst),
                    "target": _endpoint(row.target),
                    "rate": row.rate,
                }
                for row in sample.synthesis
            ],
            "signal_losses": [
                {"id": row.id, "target": _endpoint(row.target), "rate": row.rate}
                for row in sample.losses
            ],
            "transport": [
                {
                    "id": row.id,
                    "source": _endpoint(row.source),
                    "target": _endpoint(row.target),
                    "rate": row.rate,
                }
                for row in sample.transport
            ],
        }
    )


def commit_experiment(
    sample: OscillatorSample,
    *,
    design: oscillators.Design,
    observations: Sequence[Observation],
) -> oscillators.Experiment:
    if design.reference != commit_design(sample).reference:
        raise oscillators.OscillatorValidationError(
            "DESIGN_REFERENCE", "/design", "Design differs from the sample projection"
        )

    # The native validator checks completeness, duplicate assignments and port kinds.
    conditions = sample.conditions
    counts = list(conditions.initial_counts)
    groups = [
        (strain.id, strain.genetic_network.components) for strain in sample.strains
    ]
    if sample.medium is not None:
        groups.append((sample.medium.id, sample.medium.pools))
    for owner, components in groups:
        for component in components:
            if component.initial_count is not None:
                (amount,) = (
                    port.id
                    for port in component.ports
                    if port.kind == "molecular_count"
                )
                counts.append(
                    MolecularCount(
                        PortRef(owner, component.id, amount),
                        quantity=component.initial_count,
                    )
                )

    return oscillators.Experiment.from_content(
        {
            "kind": "Experiment",
            "schema_version": "0.3.0",
            "id": sample.id,
            "revision": sample.experiment_revision,
            "design": design.reference,
            "populations": [
                {"owner": population.owner, "value": population.count}
                for population in conditions.populations
            ],
            "parameters": [asdict(parameter) for parameter in conditions.parameters],
            "initial_counts": [
                {"target": _endpoint(count.target), **_quantity(count.quantity)}
                for count in counts
            ],
            "observables": [
                {"id": observation.id, "target": _endpoint(observation.target)}
                for observation in observations
            ],
            "interventions": [],
        },
        design=design,
    )
