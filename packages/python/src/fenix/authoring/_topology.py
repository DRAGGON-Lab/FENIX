"""Interaction topology shared by the Graphviz and SBOL authoring views."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._definitions import (
    ConstitutiveProduction,
    FirstOrderDecay,
    Function,
    GeneticNetwork,
    MolecularComponent,
    Molecule,
    MoleculeType,
    Protein,
    Transcript,
    _amount_ref,
    _scope_ref,
)
from ._equations import (
    _HILL,
    _LINEAR,
    _TRANSLATION,
    Binding,
    Decay,
    HillRepressed,
    HillTranscription,
    LinearWithDecay,
    PortRef,
    Translation,
)

if TYPE_CHECKING:
    from ._oscillator import OscillatorSample


_Endpoint = tuple[str, str]


@dataclass(frozen=True, slots=True)
class _Interaction:
    owner: str
    declaration: tuple[str, ...]
    kind: str
    source: _Endpoint | None
    target: _Endpoint | None


def _molecule_type(component: MolecularComponent) -> MoleculeType | None:
    if isinstance(component, Molecule):
        return component.type
    if isinstance(component, Transcript):
        return MoleculeType.RNA
    if isinstance(component, Protein):
        return MoleculeType.PROTEIN
    return None


def _function_edges(
    component: MolecularComponent,
    function: Function,
    *,
    owner: str | None,
    ports: dict[tuple[str, str], str],
) -> Iterator[tuple[str | None, str | None, str]]:
    context = f"molecule {component.id!r}, function {function.id!r}"
    owner_component = component.id

    def resolve(name: str, binding: Binding | None, kind: str) -> str:
        if not isinstance(binding, PortRef):
            raise ValueError(f"{context}: {name!r} requires a PortRef")
        if binding.owner_id is not None:
            if owner is None:
                raise ValueError(
                    f"{context}: cannot resolve explicit port owner "
                    f"{binding.owner_id!r}; pass owner_id to draw() or to_dot()"
                )
            _scope_ref(binding, owner, context)
        declared = ports.get((binding.component_id, binding.port_id))
        if declared is None:
            raise ValueError(f"{context}: unresolved {name!r} port {binding!r}")
        if declared != kind:
            raise ValueError(f"{context}: {name!r} must bind a {kind} port")
        return binding.component_id

    model = function.model
    equation = function.equation
    if isinstance(model, (ConstitutiveProduction, FirstOrderDecay)):
        production = isinstance(model, ConstitutiveProduction)
        active = function.outputs if production else function.inputs
        other = function.inputs if production else function.outputs
        name = "output" if production else "input"
        if other or len(active) > 1:
            raise ValueError(f"{context}: expected at most one {name} port only")
        ref = active[0] if active else _amount_ref(component, context)
        target = resolve(name, ref, "molecular_count")
        yield ((None, target, "production") if production else (target, None, "decay"))
        return

    bindings = function.params.bindings if function.params is not None else {}
    for name, binding in bindings.items():
        if isinstance(binding, PortRef) and (
            isinstance(equation, Decay) or name not in {"input", "output"}
        ):
            raise ValueError(f"{context}: unexpected {name!r} port binding")
    if isinstance(equation, HillTranscription):
        repressor = resolve("input", bindings.get("input"), "density_out")
        transcript = resolve("output", bindings.get("output"), "molecular_count")
        yield repressor, owner_component, "repression"
        yield owner_component, transcript, "transcription"
    elif isinstance(equation, Translation) or equation == _TRANSLATION:
        transcript = resolve("input", bindings.get("input"), "molecular_count")
        protein = resolve("output", bindings.get("output"), "molecular_count")
        if transcript != owner_component:
            raise ValueError(f"{context}: translation input must be the owning RNA")
        yield transcript, protein, "translation"
    elif isinstance(equation, Decay):
        resolve("target", _amount_ref(component, context), "molecular_count")
        yield owner_component, None, "decay"
    elif isinstance(equation, (HillRepressed, LinearWithDecay)) or equation in (
        _HILL,
        _LINEAR,
    ):
        hill = isinstance(equation, HillRepressed) or equation == _HILL
        source = resolve(
            "input", bindings.get("input"), "density_out" if hill else "molecular_count"
        )
        output = (
            bindings["output"]
            if "output" in bindings
            else _amount_ref(component, context)
        )
        target = resolve("output", output, "molecular_count")
        yield source, target, "repression" if hill else "translation"
        if hill:
            yield None, target, "production"
        yield target, None, "decay"
    else:
        law = model if model is not None else equation
        raise ValueError(f"{context}: unsupported function law {type(law).__name__}")


def _owner_ports(
    components: Sequence[MolecularComponent], owner: str | None
) -> tuple[str | None, dict[tuple[str, str], str]]:
    seen: set[str] = set()
    ports: dict[tuple[str, str], str] = {}
    for component in components:
        if component.compartment is not None:
            if owner is None:
                owner = component.compartment
            elif owner != component.compartment:
                raise ValueError(
                    f"molecule {component.id!r}: declared compartment "
                    f"{component.compartment!r} conflicts with network owner {owner!r}"
                )
        if component.id in seen:
            raise ValueError(f"duplicate molecule ID {component.id!r}")
        seen.add(component.id)
        for port in component.ports:
            key = (component.id, port.id)
            if key in ports:
                raise ValueError(
                    f"molecule {component.id!r}: duplicate port {port.id!r}"
                )
            ports[key] = port.kind
    return owner, ports


def _network_topology(
    network: GeneticNetwork, owner_id: str | None
) -> tuple[str, tuple[_Interaction, ...]]:
    owner, ports = _owner_ports(network.molecules, owner_id)
    scope = network.id if owner is None else owner
    edges = []
    for component in network.molecules:
        for function in component.functions:
            for source, target, kind in _function_edges(
                component, function, owner=owner, ports=ports
            ):
                edges.append(
                    _Interaction(
                        scope,
                        ("function", component.id, function.id),
                        kind,
                        (scope, source) if source is not None else None,
                        (scope, target) if target is not None else None,
                    )
                )
    return scope, tuple(edges)


def _sample_interactions(
    sample: OscillatorSample, members: Mapping[str, Sequence[MolecularComponent]]
) -> tuple[tuple[_Interaction, ...], dict[_Endpoint, MoleculeType]]:
    ports = {
        PortRef(owner, component, port): kind
        for owner, components in members.items()
        for (component, port), kind in _owner_ports(components, owner)[1].items()
    }
    types = {
        (owner, component.id): kind
        for owner, components in members.items()
        for component in components
        if (kind := _molecule_type(component)) is not None
    }
    interactions: list[_Interaction] = []

    def resolve(
        context: str, ref: PortRef, port_kind: str, molecule_type: MoleculeType
    ) -> _Endpoint:
        if not isinstance(ref, PortRef) or ref.owner_id is None or ref not in ports:
            raise ValueError(f"{context}: unresolved port {ref!r}")
        if ports[ref] != port_kind:
            raise ValueError(f"{context}: {ref!r} must reference a {port_kind} port")
        endpoint = ref.owner_id, ref.component_id
        if types.setdefault(endpoint, molecule_type) != molecule_type:
            raise ValueError(f"{context}: {ref!r} must reference {molecule_type}")
        return endpoint

    def local(owner: str, *endpoints: _Endpoint) -> None:
        if owner not in strains or any(endpoint[0] != owner for endpoint in endpoints):
            raise ValueError("gate and synthesis participants must share a strain")

    strains = {strain.id for strain in sample.strains}
    for gate in sample.gates:
        mrna = resolve(gate.id, gate.transcript, "molecular_count", MoleculeType.RNA)
        protein = resolve(
            gate.id, gate.protein, "molecular_count", MoleculeType.PROTEIN
        )
        sensor_type = (
            MoleculeType.PROTEIN if sample.medium is None else MoleculeType.CHEMICAL
        )
        sensor = resolve(gate.id, gate.sensor, "density_out", sensor_type)
        owner = mrna[0]
        local(owner, protein, sensor)
        declaration = ("gate", gate.id)
        interactions.extend(
            (
                _Interaction(owner, declaration, "repression", sensor, mrna),
                _Interaction(owner, declaration, "production", None, mrna),
                _Interaction(owner, declaration, "translation", mrna, protein),
                _Interaction(owner, declaration, "decay", mrna, None),
                _Interaction(owner, declaration, "decay", protein, None),
            )
        )
    for synthesis in sample.synthesis:
        catalyst = resolve(
            synthesis.id, synthesis.catalyst, "molecular_count", MoleculeType.PROTEIN
        )
        target = resolve(
            synthesis.id, synthesis.target, "molecular_count", MoleculeType.CHEMICAL
        )
        local(catalyst[0], target)
        interactions.append(
            _Interaction(
                catalyst[0], ("synthesis", synthesis.id), "synthesis", catalyst, target
            )
        )
    for loss in sample.losses:
        target = resolve(loss.id, loss.target, "molecular_count", MoleculeType.CHEMICAL)
        interactions.append(
            _Interaction(target[0], ("loss", loss.id), "decay", target, None)
        )
    for transport in sample.transport:
        source = resolve(
            transport.id, transport.source, "transport_out", MoleculeType.CHEMICAL
        )
        target = resolve(
            transport.id, transport.target, "transport_in", MoleculeType.CHEMICAL
        )
        medium = sample.medium
        if medium is None or not (
            (source[0] == medium.id and target[0] in strains)
            or (target[0] == medium.id and source[0] in strains)
        ):
            raise ValueError(
                f"{transport.id}: transport requires a strain and the medium"
            )
        interactions.append(
            _Interaction(
                sample.design_id,
                ("transport", transport.id),
                "transport",
                source,
                target,
            )
        )
    return tuple(interactions), types
