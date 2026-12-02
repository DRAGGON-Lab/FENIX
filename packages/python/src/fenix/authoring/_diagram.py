"""Graphviz diagrams of authoring networks."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Mapping
from html import escape
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING
from xml.dom.minidom import parseString

from ._definitions import MolecularComponent, MoleculeType, NetworkDiagram
from ._glyphs import _glyph, _glyph_path, _glyph_uri
from ._topology import _Endpoint, _Interaction, _molecule_type, _network_topology

if TYPE_CHECKING:
    from ._definitions import GeneticNetwork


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


def _to_dot(
    network: GeneticNetwork,
    *,
    show_decay: bool,
    owner_id: str | None,
    glyphs: bool = False,
) -> str:
    owner, interactions = _network_topology(network, owner_id)
    return _graph_dot(
        {owner: network.molecules},
        interactions,
        show_decay=show_decay,
        grouped=False,
        glyphs=glyphs,
    )


def _graph_dot(
    members: Mapping[str, Iterable[MolecularComponent]],
    interactions: Iterable[_Interaction],
    *,
    show_decay: bool,
    grouped: bool,
    types: Mapping[_Endpoint, MoleculeType] | None = None,
    glyphs: bool = False,
) -> str:
    lines = [
        "digraph {",
        "  graph [rankdir=LR, pad=0.2, nodesep=0.35, ranksep=0.7];",
        '  node [style=filled, fontname="sans-serif", color="#334155"];',
        '  edge [fontname="sans-serif", fontsize=10, color="#334155"];',
    ]
    nodes: dict[_Endpoint, str] = {}
    for index, (owner, components) in enumerate(members.items()):
        indent = "    " if grouped else "  "
        if grouped:
            lines.append(f"  subgraph cluster_{index} {{")
            lines.append(f"    label={_quote_label(owner)};")
        for component in components:
            node = f"m{len(nodes)}"
            nodes[owner, component.id] = node
            type_ = types.get((owner, component.id)) if types is not None else None
            type_ = type_ or _molecule_type(component)
            label = component.id if type_ is None else f"{component.id}\n{type_}"
            style = _NODE_STYLE[type_] if type_ else 'shape=box, fillcolor="#f1f5f9"'
            glyph = _glyph(component, type_) if glyphs else None
            node_label = (
                _quote_label(label)
                if glyph is None
                else _glyph_label(component.id, str(type_), glyph)
            )
            lines.append(f"{indent}{node} [label={node_label}, {style}];")
        if grouped:
            lines.append("  }")

    markers: set[str] = set()
    for interaction in interactions:
        label = interaction.kind
        if label == "decay" and not show_decay:
            continue
        source = _SOURCE if interaction.source is None else nodes[interaction.source]
        target = _SINK if interaction.target is None else nodes[interaction.target]
        for marker in (source, target):
            if marker in (_SOURCE, _SINK) and marker not in markers:
                lines.append(f'  {marker} [label="∅", shape=plaintext];')
                markers.add(marker)
        attributes = [f'label="{label}"']
        if label in _EDGE_STYLE:
            attributes.append(_EDGE_STYLE[label])
        lines.append(f"  {source} -> {target} [{', '.join(attributes)}];")
    return "\n".join([*lines, "}", ""])


def _glyph_label(name: str, kind: str, glyph: str) -> str:
    escaped_name = "<BR/>".join(escape(line) for line in name.splitlines()) or " "
    image = escape(str(_glyph_path(glyph)))
    return (
        '<<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0">'
        '<TR><TD FIXEDSIZE="TRUE" WIDTH="36" HEIGHT="26">'
        f'<IMG SRC="{image}" SCALE="TRUE"/></TD></TR>'
        f"<TR><TD>{escaped_name}</TD></TR>"
        f'<TR><TD><FONT POINT-SIZE="10">{kind}</FONT></TD></TR></TABLE>>'
    )


def _inline_glyphs(svg: str, expected_count: int) -> str:
    document = parseString(svg)
    images = document.getElementsByTagName("image")
    if len(images) != expected_count:
        raise RuntimeError(
            "Graphviz could not render all SBOL glyphs. Check SVG image support in dot."
        )
    for image in images:
        attribute = "xlink:href" if image.hasAttribute("xlink:href") else "href"
        name = Path(image.getAttribute(attribute)).stem
        image.setAttribute(attribute, _glyph_uri(name))
        image.setAttribute("data-sbol-glyph", name)
    root = document.documentElement
    if root is None:
        raise RuntimeError("Graphviz returned an empty SVG document")
    return root.toxml()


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
    expected_count = dot.count("<IMG SRC=")
    svg = (
        _inline_glyphs(result.stdout, expected_count)
        if expected_count
        else result.stdout
    )
    diagram = NetworkDiagram(svg)
    if path is not None:
        Path(path).write_bytes(diagram.svg.encode("utf-8"))
    return diagram
