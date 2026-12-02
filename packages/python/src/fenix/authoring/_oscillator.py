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
    Molecule,
    MoleculeType,
    Observation,
    PortRef,
    Protein,
    Strain,
    Transcript,
    _amount_ref,
    _component_owner,
    _require_fixed_strain,
    _scope_ref,
)
from ._equations import (
    Binding,
    Decay,
    HillRepressed,
    HillTranscription,
    LinearWithDecay,
    Params,
    Symbol,
    Translation,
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
    _component_owned: bool = False
    _first_transcript: str | None = None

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
        first_transcript: str | None = None,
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
            _first_transcript=first_transcript,
        )


_INPUT, _OUTPUT, _DECAY = (Symbol(name) for name in ("input", "output", "decay"))
_HILL = (
    Symbol("basal")
    + Symbol("induced") / (1 + (_INPUT / Symbol("threshold")) ** Symbol("hill_n"))
    - _DECAY * _OUTPUT
)
_TRANSLATION = Symbol("rate") * _INPUT
_LINEAR = _TRANSLATION - _DECAY * _OUTPUT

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
    roles: dict[str, str] | None = None


def _bound_port(
    name: str,
    binding: Binding | None,
    *,
    owner: str,
    ports: dict[PortRef, str],
    kind: str,
    context: str,
) -> PortRef:
    if not isinstance(binding, PortRef):
        raise ValueError(f"{context}: {name!r} requires a PortRef")
    ref = _scope_ref(binding, owner, context)
    if ref not in ports:
        raise ValueError(f"{context}: unresolved {name!r} port {ref!r}")
    if ports[ref] != kind:
        raise ValueError(f"{context}: {name!r} must bind a {kind} port")
    return ref


def _infer_roles(
    strain: Strain,
    components: Sequence[MolecularComponent],
    functions: dict[str, Function],
    ports: dict[PortRef, str],
    first_transcript: str | None,
) -> dict[str, str]:
    transcripts = {
        row.id
        for row in components
        if isinstance(row, Transcript)
        or (isinstance(row, Molecule) and row.type is MoleculeType.RNA)
    }
    proteins = {
        row.id
        for row in components
        if isinstance(row, Protein)
        or (isinstance(row, Molecule) and row.type is MoleculeType.PROTEIN)
    }
    if len(components) != 6 or len(transcripts) != 3 or len(proteins) != 3:
        raise ValueError(
            "P10 single-cell role inference requires three transcripts and three proteins"
        )
    first = min(transcripts) if first_transcript is None else first_transcript
    if first not in transcripts:
        raise ValueError(
            f"first_transcript {first!r} is not a transcript in the network"
        )

    def input_component(id: str, kind: str) -> str:
        function = functions[id]
        binding = function.params.bindings.get("input") if function.params else None
        return _bound_port(
            "input",
            binding,
            owner=strain.id,
            ports=ports,
            kind=kind,
            context=f"component {id!r}, function {function.id!r}",
        ).component_id

    translated = {input_component(id, "molecular_count"): id for id in proteins}
    if translated.keys() != transcripts:
        raise ValueError(
            "P10 single-cell requires one protein translated from each transcript"
        )
    repressed = {input_component(id, "density_out"): id for id in transcripts}
    if repressed.keys() != proteins:
        raise ValueError(
            "P10 single-cell requires each protein to repress one transcript"
        )

    roles = {}
    transcript = first
    for index in (1, 2, 3):
        protein = translated[transcript]
        roles[transcript] = f"m{index}"
        roles[protein] = f"p{index}"
        transcript = repressed[protein]
    if len(roles) != 6 or transcript != first:
        raise ValueError(
            "P10 single-cell repression edges must form one three-gene ring"
        )
    return roles


def _project_function(
    component: MolecularComponent,
    function: Function,
    owner: str,
    ports: dict[PortRef, str],
    roles: dict[str, str],
) -> tuple[PortRef, PortRef, list[OscillatorParameter], list[ParameterValue]]:
    context = f"component {component.id!r}, function {function.id!r}"
    role = roles[component.id]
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
    expected = {"input", *(row[0] for row in required)}
    provided = bindings.keys() - {"output"}
    if provided != expected:
        missing = sorted(expected - provided)
        extra = sorted(provided - expected)
        raise ValueError(
            f"{context}: missing bindings {missing}, extra bindings {extra}"
        )

    input_ref = _bound_port(
        "input",
        bindings["input"],
        owner=owner,
        ports=ports,
        kind=input_kind,
        context=context,
    )
    if roles[input_ref.component_id] != input_role:
        raise ValueError(
            f"{context}: 'input' must bind the {input_kind} port of {input_role}"
        )
    output = (
        bindings["output"] if "output" in bindings else _amount_ref(component, context)
    )
    output_ref = _bound_port(
        "output",
        output,
        owner=owner,
        ports=ports,
        kind="molecular_count",
        context=context,
    )
    if output_ref.component_id != component.id:
        raise ValueError(
            f"{context}: 'output' must bind the molecular_count port of {role}"
        )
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


def _expression_components(strain: Strain) -> list[MolecularComponent]:
    components = []
    ids = set()
    for molecule in strain.genetic_network.molecules:
        if molecule.id in ids:
            raise ValueError(f"duplicate molecule ID {molecule.id!r}")
        ids.add(molecule.id)
        if isinstance(molecule, Molecule):
            if molecule.type is MoleculeType.DNA:
                if molecule.initial_count is not None:
                    raise ValueError(
                        f"P10 DNA molecule {molecule.id!r} cannot have an initial count"
                    )
                continue
            if molecule.type not in (MoleculeType.RNA, MoleculeType.PROTEIN):
                raise ValueError(
                    f"P10 single-cell does not support {molecule.type} molecule {molecule.id!r}"
                )
        components.append(molecule)
    return components


def _owned_expression_functions(
    strain: Strain, ports: dict[PortRef, str]
) -> dict[str, Function]:
    """Project DNA transcription, RNA translation and decay into P10 gates."""
    transcription: dict[str, Function] = {}
    translation: dict[str, Function] = {}
    decay: dict[str, Binding] = {}
    function_ids: set[str] = set()
    expected_laws: dict[MoleculeType, set[type]] = {
        MoleculeType.DNA: {HillTranscription},
        MoleculeType.RNA: {Translation, Decay},
        MoleculeType.PROTEIN: {Decay},
    }
    state_types = {
        molecule.id: molecule.type
        for molecule in strain.genetic_network.molecules
        if isinstance(molecule, Molecule) and molecule.type is not MoleculeType.DNA
    }
    for molecule in strain.genetic_network.molecules:
        if not isinstance(molecule, Molecule):
            raise ValueError(
                "DNA-owned transcription requires typed Molecule declarations"
            )
        laws = set()
        for function in molecule.functions:
            context = f"molecule {molecule.id!r}, function {function.id!r}"
            if function.id in function_ids:
                raise ValueError(f"{context}: duplicate function ID")
            function_ids.add(function.id)
            equation = function.equation
            law = Translation if equation == _TRANSLATION else type(equation)
            if law in laws:
                raise ValueError(f"{context}: duplicate {law.__name__} equation")
            laws.add(law)
            if function.params is None:
                raise ValueError(f"{context}: expected equation bindings")
            bindings = function.params.bindings

            if molecule.type is MoleculeType.DNA and law is HillTranscription:
                target = _bound_port(
                    "output",
                    bindings.get("output"),
                    owner=strain.id,
                    ports=ports,
                    kind="molecular_count",
                    context=context,
                )
                if state_types[target.component_id] is not MoleculeType.RNA:
                    raise ValueError(f"{context}: transcription output must be RNA")
                if target.component_id in transcription:
                    raise ValueError(
                        f"{context}: duplicate transcription output {target.component_id!r}"
                    )
                transcription[target.component_id] = function
            elif molecule.type is MoleculeType.RNA and law is Translation:
                source = _bound_port(
                    "input",
                    bindings.get("input"),
                    owner=strain.id,
                    ports=ports,
                    kind="molecular_count",
                    context=context,
                )
                target = _bound_port(
                    "output",
                    bindings.get("output"),
                    owner=strain.id,
                    ports=ports,
                    kind="molecular_count",
                    context=context,
                )
                if source.component_id != molecule.id:
                    raise ValueError(
                        f"{context}: translation input must be the owning RNA"
                    )
                if state_types[target.component_id] is not MoleculeType.PROTEIN:
                    raise ValueError(f"{context}: translation output must be protein")
                if target.component_id in translation:
                    raise ValueError(
                        f"{context}: duplicate translation output {target.component_id!r}"
                    )
                translation[target.component_id] = function
            elif molecule.type is not MoleculeType.DNA and law is Decay:
                if bindings.keys() != {"decay"}:
                    raise ValueError(f"{context}: expected only the 'decay' parameter")
                decay[molecule.id] = bindings["decay"]
            else:
                raise ValueError(
                    f"{context}: {law.__name__} is not supported on {molecule.type}"
                )

        expected = expected_laws[molecule.type]
        if laws != expected:
            names = ", ".join(sorted(law.__name__ for law in expected))
            raise ValueError(f"molecule {molecule.id!r}: expected {names}")

    functions = {}
    for id, type_ in state_types.items():
        producers = transcription if type_ is MoleculeType.RNA else translation
        equation = HillRepressed() if type_ is MoleculeType.RNA else LinearWithDecay()
        producer = producers.get(id)
        if producer is None or producer.params is None:
            raise ValueError(f"molecule {id!r}: missing production function")
        bindings = producer.params.bindings
        if "decay" in bindings:
            raise ValueError(
                f"function {producer.id!r}: decay belongs to its own function"
            )
        functions[id] = Function(
            producer.id, equation=equation, params=Params(**bindings, decay=decay[id])
        )
    return functions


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
    components = _expression_components(strain)
    ports = {
        strain.port(component.id, port.id): port.kind
        for component in components
        for port in component.ports
    }
    if any(
        isinstance(molecule, Molecule)
        and molecule.type is MoleculeType.DNA
        and molecule.functions
        for molecule in strain.genetic_network.molecules
    ):
        functions_by_component = _owned_expression_functions(strain, ports)
    else:
        functions_by_component = {}
        function_ids = set()
        for component in components:
            if len(component.functions) != 1:
                raise ValueError(
                    f"component {component.id!r}: expected one function, "
                    f"got {[function.id for function in component.functions]!r}"
                )
            (function,) = component.functions
            if function.id in function_ids:
                raise ValueError(
                    f"component {component.id!r}, function {function.id!r}: "
                    "duplicate function ID"
                )
            function_ids.add(function.id)
            functions_by_component[component.id] = function

    explicit = {
        component.id: component.role
        for component in components
        if component.role is not None
    }
    if strain.role is not None or explicit:
        if strain.role is None or len(explicit) != len(components):
            raise ValueError(
                "P10 single-cell does not support partial role assignments"
            )
        if len(explicit) != 6 or set(explicit.values()) != {
            "m1",
            "m2",
            "m3",
            "p1",
            "p2",
            "p3",
        }:
            raise ValueError(
                "component-owned P10 requires all six transcript and protein roles"
            )
        if (
            sample._first_transcript is not None
            and explicit.get(sample._first_transcript) != "m1"
        ):
            raise ValueError("first_transcript must match the explicit m1 role")
        roles = explicit
    else:
        roles = _infer_roles(
            strain, components, functions_by_component, ports, sample._first_transcript
        )

    parameters = []
    values = []
    functions = {}
    for component in components:
        function = functions_by_component[component.id]
        input_ref, output, declared, assigned = _project_function(
            component, function, strain.id, ports, roles
        )
        functions[roles[component.id]] = (function.id, input_ref, output)
        parameters.extend(declared)
        values.extend(assigned)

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
        roles,
    )


def _endpoint(ref: PortRef) -> dict[str, str]:
    if type(ref) is not PortRef or ref.owner_id is None:
        raise TypeError("expected an owner-scoped PortRef")
    return {"owner": ref.owner_id, "species": ref.component_id, "port": ref.port_id}


def _scenario_endpoint(sample: OscillatorSample, ref: PortRef) -> dict[str, str]:
    if sample.profile == "repressilator.single_cell.v1" and len(sample.strains) == 1:
        if type(ref) is not PortRef:
            raise TypeError("expected a PortRef")
        ref = _scope_ref(ref, sample.strains[0].id, "P10 single-cell")
    return _endpoint(ref)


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
    roles: dict[str, str] | None = None,
) -> dict[str, Any]:
    species = []
    for component in components:
        if roles is not None and component.id not in roles:
            # DNA-owned functions project onto the RNA states.
            continue
        _component_owner(component, id)
        if component.functions and roles is None:
            raise ValueError(
                "P10 functions must be declared as gates, synthesis, losses or transport"
            )
        species.append(
            {
                "id": component.id,
                "role": component.role if roles is None else roles[component.id],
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
                "cell"
                if projection.roles is not None and strain.role is None
                else strain.role,
                strain.chassis.cell_volume,
                strain.genetic_network.components,
                roles=projection.roles,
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
                {
                    "target": _scenario_endpoint(sample, count.target),
                    **_quantity(count.quantity),
                }
                for count in counts
            ],
            "observables": [
                {
                    "id": observation.id,
                    "target": _scenario_endpoint(sample, observation.target),
                }
                for observation in observations
            ],
            "interventions": [],
        },
        design=design,
    )
