"""Graphviz diagrams of authoring networks."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from ._definitions import (
    ConstitutiveProduction,
    FirstOrderDecay,
    MolecularComponent,
    Molecule,
    MoleculeType,
    NetworkDiagram,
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
    from ._definitions import Function, GeneticNetwork


_NODE_STYLE = {
    MoleculeType.DNA: 'shape=box, fillcolor="#e0e7ff"',
    MoleculeType.RNA: 'shape=note, fillcolor="#ccfbf1"',
    MoleculeType.PROTEIN: 'shape=ellipse, fillcolor="#fef3c7"',
    MoleculeType.CHEMICAL: 'shape=hexagon, fillcolor="#fce7f3"',
    MoleculeType.COMPLEX: 'shape=octagon, fillcolor="#ede9fe"',
}
_EDGE_STYLE = {
    "repression": 'arrowhead=tee, constraint=false, color="#9f1239", fontcolor="#9f1239"',
    "decay": 'constraint=false, style=dashed, color="#64748b", fontcolor="#475569"',
}
_SOURCE = "source"
_SINK = "sink"


def _quote_label(label: str) -> str:
    # Graphviz expands backslash escapes even inside a quoted label.
    escaped = label.replace("\\", "\\\\").replace('"', '\\"')
    escaped = escaped.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
    return '"' + escaped + '"'


def _molecule_type(component: MolecularComponent) -> MoleculeType | None:
    if isinstance(component, Molecule):
        return component.type
    if isinstance(component, Transcript):
        return MoleculeType.RNA
    if isinstance(component, Protein):
        return MoleculeType.PROTEIN
    return None


def _interactions(
    component: MolecularComponent,
    function: Function,
    *,
    owner: str | None,
    nodes: dict[str, str],
    ports: dict[tuple[str, str], str],
) -> Iterator[tuple[str, str, str]]:
    context = f"molecule {component.id!r}, function {function.id!r}"
    own_node = nodes[component.id]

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
        return nodes[binding.component_id]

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
        yield (
            (_SOURCE, target, "production") if production else (target, _SINK, "decay")
        )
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
        yield repressor, own_node, "repression"
        yield own_node, transcript, "transcription"
    elif isinstance(equation, Translation) or equation == _TRANSLATION:
        transcript = resolve("input", bindings.get("input"), "molecular_count")
        protein = resolve("output", bindings.get("output"), "molecular_count")
        if transcript != own_node:
            raise ValueError(f"{context}: translation input must be the owning RNA")
        yield transcript, protein, "translation"
    elif isinstance(equation, Decay):
        resolve("target", _amount_ref(component, context), "molecular_count")
        yield own_node, _SINK, "decay"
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
        yield target, _SINK, "decay"
    else:
        law = model if model is not None else equation
        raise ValueError(f"{context}: unsupported function law {type(law).__name__}")


def _to_dot(network: GeneticNetwork, *, show_decay: bool, owner_id: str | None) -> str:
    lines = [
        "digraph {",
        "  graph [rankdir=LR, pad=0.2, nodesep=0.35, ranksep=0.7];",
        '  node [style=filled, fontname="sans-serif", color="#334155"];',
        '  edge [fontname="sans-serif", fontsize=10, color="#334155"];',
    ]
    nodes: dict[str, str] = {}
    ports: dict[tuple[str, str], str] = {}
    for index, component in enumerate(network.molecules):
        if component.compartment is not None:
            if owner_id is None:
                owner_id = component.compartment
            elif owner_id != component.compartment:
                raise ValueError(
                    f"molecule {component.id!r}: declared compartment "
                    f"{component.compartment!r} conflicts with network owner {owner_id!r}"
                )
        if component.id in nodes:
            raise ValueError(f"duplicate molecule ID {component.id!r}")
        node = nodes[component.id] = f"m{index}"
        for port in component.ports:
            key = (component.id, port.id)
            if key in ports:
                raise ValueError(
                    f"molecule {component.id!r}: duplicate port {port.id!r}"
                )
            ports[key] = port.kind
        type_ = _molecule_type(component)
        label = component.id if type_ is None else f"{component.id}\n{type_}"
        style = _NODE_STYLE[type_] if type_ else 'shape=box, fillcolor="#f1f5f9"'
        lines.append(f"  {node} [label={_quote_label(label)}, {style}];")

    markers: set[str] = set()
    for component in network.molecules:
        for function in component.functions:
            for source, target, label in _interactions(
                component, function, owner=owner_id, nodes=nodes, ports=ports
            ):
                if label == "decay" and not show_decay:
                    continue
                for marker in (source, target):
                    if marker in (_SOURCE, _SINK) and marker not in markers:
                        lines.append(f'  {marker} [label="∅", shape=plaintext];')
                        markers.add(marker)
                attributes = [f'label="{label}"']
                if label in _EDGE_STYLE:
                    attributes.append(_EDGE_STYLE[label])
                lines.append(f"  {source} -> {target} [{', '.join(attributes)}];")
    return "\n".join([*lines, "}", ""])


def _render(dot: str, path: str | PathLike[str] | None) -> NetworkDiagram:
    try:
        result = subprocess.run(
            ["dot", "-Tsvg"],
            input=dot,
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "Graphviz 'dot' was not found. Install Graphviz and add dot to PATH, "
            "or use network.to_dot() to export DOT."
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Graphviz dot failed: {exc.stderr.strip()}") from exc
    diagram = NetworkDiagram(result.stdout)
    if path is not None:
        Path(path).write_bytes(diagram.svg.encode("utf-8"))
    return diagram
