"""A view of strains, their authored DNA order, and their interactions."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from html import escape
from os import PathLike
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING
from uuid import uuid4

from ._definitions import MolecularComponent, MoleculeType, Sample, Strain
from ._diagram import _graph_dot, _render
from ._glyphs import _glyph_uri, _sequence_glyph
from ._oscillator import OscillatorSample
from ._topology import (
    _Endpoint,
    _Interaction,
    _molecule_type,
    _network_topology,
    _sample_interactions,
)

if TYPE_CHECKING:
    import sbol3


@dataclass(frozen=True, slots=True)
class GenomicDiagram:
    """Self-contained HTML for notebook display or saving to a file."""

    html: str = field(repr=False)

    def _repr_html_(self) -> str:
        return self.html


@dataclass(frozen=True, slots=True)
class GenomicNetwork:
    """Authoring view over the same declarations used to commit the sample."""

    sample: Sample | OscillatorSample
    layouts: Mapping[str, Sequence[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        members = self._members()
        strains = {strain.id for strain in self._strains}
        layouts = {}
        for owner, order in self.layouts.items():
            if owner not in strains:
                raise ValueError(f"DNA layout refers to unknown strain {owner!r}")
            if not isinstance(order, Sequence) or isinstance(order, (str, bytes)):
                raise TypeError(f"{owner!r}: DNA layout requires a sequence of DNA IDs")
            dna = {
                component.id
                for component in members[owner]
                if _molecule_type(component) is MoleculeType.DNA
            }
            ids = tuple(order)
            if len(set(ids)) != len(ids):
                raise ValueError(f"{owner!r}: DNA layout contains duplicate IDs")
            for id_ in ids:
                if id_ not in dna:
                    raise ValueError(
                        f"{owner!r}: DNA layout refers to unknown DNA {id_!r}"
                    )
            layouts[owner] = ids
        object.__setattr__(self, "layouts", MappingProxyType(layouts))

    @classmethod
    def from_sample(
        cls,
        sample: Sample | OscillatorSample,
        *,
        layouts: Mapping[str, Sequence[str]] | None = None,
    ) -> GenomicNetwork:
        """Use strain IDs and explicitly ordered DNA molecule IDs for layouts."""
        return cls(sample, {} if layouts is None else layouts)

    @property
    def _strains(self) -> Sequence[Strain]:
        return (
            (self.sample.strain,)
            if isinstance(self.sample, Sample)
            else self.sample.strains
        )

    def _members(self) -> dict[str, Sequence[MolecularComponent]]:
        members = {}
        for strain in self._strains:
            if strain.id in members:
                raise ValueError(f"duplicate strain ID {strain.id!r}")
            members[strain.id] = strain.genetic_network.molecules
        if not members:
            raise ValueError("a genomic network requires a strain")
        if isinstance(self.sample, OscillatorSample) and self.sample.medium is not None:
            medium = self.sample.medium
            if medium.id in members:
                raise ValueError(f"medium ID {medium.id!r} conflicts with a strain")
            members[medium.id] = medium.pools
        return members

    def _interactions(
        self, members: Mapping[str, Sequence[MolecularComponent]]
    ) -> tuple[tuple[_Interaction, ...], dict[_Endpoint, MoleculeType]]:
        if (
            isinstance(self.sample, OscillatorSample)
            and not self.sample._component_owned
        ):
            if any(
                component.functions for parts in members.values() for component in parts
            ):
                raise ValueError(
                    "explicit oscillator samples require declared interactions"
                )
            return _sample_interactions(self.sample, members)
        if isinstance(self.sample, OscillatorSample) and (
            self.sample.medium is not None
            or self.sample.gates
            or self.sample.synthesis
            or self.sample.losses
            or self.sample.transport
        ):
            raise ValueError(
                "component-owned samples require component-owned interactions"
            )
        edges: list[_Interaction] = []
        for strain in self._strains:
            edges.extend(_network_topology(strain.genetic_network, strain.id)[1])
        return tuple(edges), {}

    def draw(
        self,
        *,
        show_internal: bool = False,
        glyphs: bool = False,
        path: str | PathLike[str] | None = None,
    ) -> GenomicDiagram:
        """Draw the sample overview with selectable strain interaction graphs."""
        members = self._members()
        interactions, types = self._interactions(members)
        id_ = "genomic-" + uuid4().hex

        def graph(
            view_members: Mapping[str, Sequence[MolecularComponent]], suffix: str
        ) -> str:
            local = [
                edge
                for edge in interactions
                if all(
                    endpoint is None or endpoint[0] in view_members
                    for endpoint in (edge.source, edge.target)
                )
            ]
            svg = _render(
                _graph_dot(
                    view_members,
                    local,
                    grouped=len(view_members) > 1,
                    show_decay=show_internal,
                    types=types,
                    glyphs=glyphs,
                ),
                None,
            ).svg
            return re.sub(
                r' id="([^"]+)"',
                rf' id="{id_}-{suffix}-\g<1>"',
                svg[svg.index("<svg") :],
            )

        inputs = []
        panels = []
        choices = []
        styles = []
        for index, strain in enumerate(self._strains, start=1):
            label = escape(strain.id)
            choices.append(f'<label for="{id_}-{index}">{label}</label>')
            svg = graph({strain.id: members[strain.id]}, str(index))
            panels.append(
                f'<section id="{id_}-panel-{index}" aria-label="{label}">'
                f'<label for="{id_}-0">Back to overview</label><h4>{label}</h4>'
                f'<div class="genomic-graph">{svg}</div></section>'
            )
        for index in range(len(panels) + 1):
            label = "Overview" if index == 0 else self._strains[index - 1].id
            checked = " checked" if index == 0 else ""
            inputs.append(
                f'<input type="radio" name="{id_}" id="{id_}-{index}"'
                f' aria-label="{escape(label)}"{checked}>'
            )
            styles.append(
                f"#{id_}-{index}:checked ~ .genomic-panels > #{id_}-panel-{index}"
                " {display: block}"
            )

        overview = f'<div class="genomic-strains">{"".join(choices)}</div>'
        if show_internal:
            dna = []
            for owner, order in self.layouts.items():
                if order:
                    if glyphs:
                        parts = {
                            component.id: component for component in members[owner]
                        }
                        items = "".join(
                            _layout_item(part, _sequence_glyph(parts[part]))
                            for part in order
                        )
                        dna.append(
                            f"<h4>{escape(owner)} DNA order</h4>"
                            f'<ol class="genomic-layout">{items}</ol>'
                        )
                    else:
                        items = "".join(f"<li>{escape(part)}</li>" for part in order)
                        dna.append(
                            f"<h4>{escape(owner)} DNA order</h4><ol>{items}</ol>"
                        )
            svg = graph(members, "overview")
            overview += f'{"".join(dna)}<div class="genomic-graph">{svg}</div>'

        html = f"""
<div id="{id_}" class="fenix-genomic">
<style>
#{id_} > input {{position: absolute; opacity: 0; width: 1px; height: 1px;}}
#{id_} .genomic-panels > section {{display: none;}}
#{id_}:focus-within .genomic-panels {{outline: 2px solid #467b82;}}
#{id_} label {{display: inline-block; cursor: pointer; padding: .45em .9em;
    border: 1px solid #467b82; border-radius: .4em;}}
#{id_} .genomic-strains {{display: flex; flex-wrap: wrap; gap: .7em; margin: .4em 0;}}
#{id_} .genomic-strains label {{border-radius: 2em; background: #d9f2eb; color: #143c39;}}
#{id_} .genomic-graph {{overflow: auto; margin: .5em 0;}}
#{id_} .genomic-layout {{display: flex; list-style: none; overflow: auto; padding: 0;}}
#{id_} .genomic-layout li {{position: relative; min-width: 5em; text-align: center; padding: 0 .5em;}}
#{id_} .genomic-layout li::before {{content: ""; position: absolute; left: 0; right: 0;
    top: 37px; border-top: 1px solid currentColor;}}
#{id_} .genomic-layout img {{display: block; position: relative; margin: 0 auto .25em;}}
{"".join(styles)}
</style>
{"".join(inputs)}
<div class="genomic-panels">
<section id="{id_}-panel-0" aria-label="Strain overview">{overview}</section>
{"".join(panels)}
</div>
</div>
""".strip()
        if path is not None:
            Path(path).write_text(html, encoding="utf-8")
        return GenomicDiagram(html)

    def to_sbol(
        self,
        *,
        namespace: str,
        path: str | PathLike[str] | None = None,
        file_format: str = "rdfxml",
    ) -> sbol3.Document:
        """Return a validated SBOL3 document for this authored sample."""
        from ._sbol import _genomic_document

        return _genomic_document(self, namespace, path, file_format)


def _layout_item(name: str, glyph: str | None) -> str:
    glyph = glyph or "replacement-glyph"
    return (
        f'<li><img alt="" width="44" height="44" data-sbol-glyph="{glyph}" '
        f'src="{_glyph_uri(glyph)}">{escape(name)}</li>'
    )
