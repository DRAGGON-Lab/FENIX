"""Typed authoring for the two closed P10 repressilator templates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import KW_ONLY, asdict, dataclass
from typing import Any, Literal

from .. import oscillators
from ..bioir import Quantity
from ..oscillators._binding import GATE_RATES
from ._definitions import (
    Function,
    MolecularComponent,
    Observation,
    PortRef,
    Strain,
    _require_fixed_strain,
)
from ._equations import HillRepressed, LinearWithDecay, Symbol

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
    _component_owned: bool = False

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

    @classmethod
    def from_strain(
        cls,
        id: str,
        strain: Strain,
        *,
        initial_counts: Sequence[MolecularCount],
        design_id: str,
        design_revision: int,
        experiment_revision: int = 1,
    ) -> OscillatorSample:
        """Author a single-cell P10 sample with functions on the components."""
        return cls(
            id=id,
            profile="repressilator.single_cell.v1",
            design_id=design_id,
            design_revision=design_revision,
            experiment_revision=experiment_revision,
            strains=(strain,),
            parameters=(),
            gates=(),
            conditions=OscillatorConditions(
                parameters=(), initial_counts=initial_counts
            ),
            _component_owned=True,
        )


_INPUT, _OUTPUT, _DECAY = (Symbol(name) for name in ("input", "output", "decay"))
_HILL = (
    Symbol("basal")
    + Symbol("induced") / (1 + (_INPUT / Symbol("threshold")) ** Symbol("hill_n"))
    - _DECAY * _OUTPUT
)
_LINEAR = Symbol("rate") * _INPUT - _DECAY * _OUTPUT

_HILL_BINDINGS = (
    ("basal", "basal", "molecule/s", "per_representative_cell"),
    ("induced", "induced", "molecule/s", "per_representative_cell"),
    ("threshold", "threshold", "molecule/L", "density"),
    ("hill_n", "hill_n", "1", "dimensionless"),
    ("decay", "mrna_decay", "1/s", "first_order"),
)
_LINEAR_BINDINGS = (
    ("rate", "translation", "1/s", "protein_per_transcript"),
    ("decay", "protein_decay", "1/s", "first_order"),
)


@dataclass(frozen=True, slots=True)
class _Projection:
    parameters: Sequence[OscillatorParameter]
    gates: Sequence[NotGate]
    values: Sequence[ParameterValue]


def _project_function(
    component: MolecularComponent,
    function: Function,
    ports: dict[PortRef, tuple[str | None, str]],
) -> tuple[PortRef, PortRef, list[OscillatorParameter], list[ParameterValue]]:
    context = f"component {component.id!r}, function {function.id!r}"
    role = component.role
    if role is None or role not in ("m1", "m2", "m3", "p1", "p2", "p3"):
        raise ValueError(f"{context}: expected a P10 transcript or protein role")
    index = role[1]
    equation = function.equation
    required: Sequence[tuple[str, str, str, str]]
    if role.startswith("m"):
        if type(equation) is not HillRepressed and equation != _HILL:
            raise ValueError(f"{context}: expected a P10 HillRepressed equation")
        required = _HILL_BINDINGS
        input_role = f"p{(int(index) + 1) % 3 + 1}"
        input_kind = "density_out"
    else:
        if type(equation) is not LinearWithDecay and equation != _LINEAR:
            raise ValueError(f"{context}: expected a P10 LinearWithDecay equation")
        required = _LINEAR_BINDINGS
        input_role = f"m{index}"
        input_kind = "molecular_count"
    if function.params is None:
        raise ValueError(f"{context}: expected equation bindings")
    bindings = function.params.bindings
    expected = {"input", "output", *(row[0] for row in required)}
    if bindings.keys() != expected:
        missing = sorted(expected - bindings.keys())
        extra = sorted(bindings.keys() - expected)
        raise ValueError(
            f"{context}: missing bindings {missing}, extra bindings {extra}"
        )

    def bound_port(name: str, role: str, kind: str) -> PortRef:
        ref = bindings[name]
        if not isinstance(ref, PortRef):
            raise ValueError(f"{context}: {name!r} requires a PortRef")
        if ref not in ports:
            raise ValueError(f"{context}: unresolved {name!r} port {ref!r}")
        if ports[ref] != (role, kind) or (
            name == "output" and ref.component_id != component.id
        ):
            raise ValueError(f"{context}: {name!r} must bind the {kind} port of {role}")
        return ref

    input_ref = bound_port("input", input_role, input_kind)
    output_ref = bound_port("output", role, "molecular_count")
    declarations = []
    values = []
    for name, field, unit, basis in required:
        binding = bindings[name]
        if not isinstance(binding, tuple) or binding[1] != unit:
            raise ValueError(f"{context}: {name!r} requires a scalar in {unit!r}")
        parameter_role = GATE_RATES[field][0] + index
        id = f"par_{parameter_role}"
        declarations.append(
            OscillatorParameter(id, role=parameter_role, unit=unit, basis=basis)
        )
        values.append(ParameterValue(id, value=binding[0], unit=unit))
    return input_ref, output_ref, declarations, values


def _project(sample: OscillatorSample) -> _Projection:
    if not sample._component_owned:
        return _Projection(
            sample.parameters, sample.gates, sample.conditions.parameters
        )
    if (
        sample.profile != "repressilator.single_cell.v1"
        or len(sample.strains) != 1
        or sample.parameters
        or sample.gates
    ):
        raise ValueError(
            "component-owned P10 requires one strain with equation bindings"
        )
    (strain,) = sample.strains
    components = strain.genetic_network.components
    ports = {
        strain.port(component.id, port.id): (component.role, port.kind)
        for component in components
        for port in component.ports
    }
    parameters = []
    values = []
    functions = {}
    ids = set()
    for component in components:
        if len(component.functions) != 1:
            raise ValueError(
                f"component {component.id!r}: expected one function, "
                f"got {[function.id for function in component.functions]!r}"
            )
        (function,) = component.functions
        if function.id in ids or component.role in functions:
            raise ValueError(
                f"component {component.id!r}, function {function.id!r}: "
                "duplicate function ID or component role"
            )
        ids.add(function.id)
        input_ref, output, declared, assigned = _project_function(
            component, function, ports
        )
        functions[component.role] = (function.id, input_ref, output)
        parameters.extend(declared)
        values.extend(assigned)

    if functions.keys() != {"m1", "m2", "m3", "p1", "p2", "p3"}:
        raise ValueError(
            "component-owned P10 requires all six transcript and protein roles"
        )
    gates = []
    for index in (1, 2, 3):
        id, sensor, transcript = functions[f"m{index}"]
        _, _, protein = functions[f"p{index}"]
        gates.append(
            NotGate(
                id,
                role=f"g{index}",
                transcript=transcript,
                protein=protein,
                sensor=sensor,
                parameters=GateParameters(
                    **{
                        name: f"par_{prefix}{index}"
                        for name, (prefix, _) in GATE_RATES.items()
                    }
                ),
            )
        )
    return _Projection(
        sorted(parameters, key=lambda parameter: parameter.role),
        gates,
        [
            *sorted(values, key=lambda value: value.parameter),
            *sample.conditions.parameters,
        ],
    )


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
    *,
    component_owned: bool = False,
) -> dict[str, Any]:
    species = []
    for component in components:
        if component.compartment != id:
            raise ValueError(f"{component.id!r} must be in its declared owner {id!r}")
        if component.functions and not component_owned:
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
    return _commit_design(sample, _project(sample))


def _commit_design(
    sample: OscillatorSample, projection: _Projection
) -> oscillators.Design:
    owners = []
    for strain in sample.strains:
        _require_fixed_strain(strain, "P10")
        owners.append(
            _owner(
                strain.id,
                strain.role,
                strain.chassis.cell_volume,
                strain.genetic_network.components,
                component_owned=sample._component_owned,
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
            "parameters": [asdict(parameter) for parameter in projection.parameters],
            "gates": [
                {
                    "id": gate.id,
                    "role": gate.role,
                    "transcript": _endpoint(gate.transcript),
                    "protein": _endpoint(gate.protein),
                    "sensor": _endpoint(gate.sensor),
                    "parameters": asdict(gate.parameters),
                }
                for gate in projection.gates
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
    projection = _project(sample)
    if design.reference != _commit_design(sample, projection).reference:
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
            "parameters": [asdict(parameter) for parameter in projection.values],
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
