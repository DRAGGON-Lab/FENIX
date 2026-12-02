"""Optional SBOL3 export of authored topology and explicitly ordered DNA."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from itertools import pairwise
from os import PathLike
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ._definitions import Molecule, MoleculeType, _is_absolute_sbol_uri
from ._topology import _Endpoint, _Interaction, _molecule_type, _network_topology

if TYPE_CHECKING:
    from ._definitions import GeneticNetwork, MolecularComponent
    from ._genomic import GenomicNetwork

try:
    import sbol3
except ModuleNotFoundError as exc:
    if exc.name != "sbol3":
        raise
    raise RuntimeError("SBOL3 export requires the fenix-bio[sbol] extra") from exc


_FORMATS = {
    "rdfxml": sbol3.RDF_XML,
    "turtle": sbol3.TURTLE,
    "ntriples": sbol3.SORTED_NTRIPLES,
}

_TYPES = {
    MoleculeType.DNA: sbol3.SBO_DNA,
    MoleculeType.RNA: sbol3.SBO_RNA,
    MoleculeType.PROTEIN: sbol3.SBO_PROTEIN,
    MoleculeType.CHEMICAL: sbol3.SBO_SIMPLE_CHEMICAL,
    MoleculeType.COMPLEX: sbol3.SBO_NON_COVALENT_COMPLEX,
}
_INTERACTIONS = {
    "repression": (sbol3.SBO_INHIBITION, sbol3.SBO_INHIBITOR, sbol3.SBO_INHIBITED),
    "production": (sbol3.SBO_GENETIC_PRODUCTION, None, sbol3.SBO_PRODUCT),
    "transcription": (
        sbol3.SBO_GENETIC_PRODUCTION,
        sbol3.SBO_TEMPLATE,
        sbol3.SBO_PRODUCT,
    ),
    "translation": (
        sbol3.SBO_GENETIC_PRODUCTION,
        sbol3.SBO_TEMPLATE,
        sbol3.SBO_PRODUCT,
    ),
    "decay": (sbol3.SBO_DEGRADATION, sbol3.SBO_REACTANT, None),
    "synthesis": (
        sbol3.SBO_BIOCHEMICAL_REACTION,
        sbol3.SBO_NS + "0000013",
        sbol3.SBO_PRODUCT,
    ),
    "transport": (sbol3.SBO_NS + "0000185", sbol3.SBO_REACTANT, sbol3.SBO_PRODUCT),
}

_ENDPOINT_TYPES = {
    "repression": (
        {MoleculeType.CHEMICAL, MoleculeType.PROTEIN},
        {MoleculeType.DNA, MoleculeType.RNA},
    ),
    "transcription": ({MoleculeType.DNA}, {MoleculeType.RNA}),
    "translation": ({MoleculeType.RNA}, {MoleculeType.PROTEIN}),
}


def _id(prefix: str, *names: str) -> str:
    # Length prefixes distinguish names that contain escaped delimiters.
    tokens = [
        re.sub(r"[^a-zA-Z0-9]", lambda match: f"_u{ord(match[0]):x}_", name)
        for name in names
    ]
    return prefix + "_" + "__".join(f"{len(token)}_{token}" for token in tokens)


def _absolute_uri(value: str, *, namespace: bool) -> str:
    if not _is_absolute_sbol_uri(value):
        raise ValueError(f"invalid absolute SBOL URI {value!r}")
    parts = urlsplit(value)
    web = parts.scheme in {"http", "https"} and parts.hostname is not None
    if namespace:
        if (
            web
            and not parts.query
            and not parts.fragment
            and "?" not in value
            and "#" not in value
        ):
            return value.rstrip("/")
        raise ValueError(
            "SBOL namespace requires an absolute HTTP(S) URI without a query or fragment"
        )
    return value


def _named(item: Any, display_id: str) -> Any:
    # pySBOL3 mints an owned object's URI from its display ID when it is
    # appended. Set that ID first so unrelated insertions preserve identities.
    item._display_id = display_id
    return item


def _component(
    namespace: str, display_id: str, name: str, type_: str, *, roles: Sequence[str] = ()
) -> sbol3.Component:
    return sbol3.Component(
        f"{namespace}/{display_id}",
        type_,
        namespace=namespace,
        name=name,
        roles=list(roles),
    )


def _export(
    *,
    namespace: str,
    assembly: str | None,
    members: Mapping[str, Sequence[MolecularComponent]],
    interactions: Sequence[_Interaction],
    types: Mapping[_Endpoint, MoleculeType],
    layouts: Mapping[str, Sequence[str]],
    path: str | PathLike[str] | None,
    file_format: str,
) -> sbol3.Document:
    if file_format not in _FORMATS:
        raise ValueError(f"unsupported SBOL3 format {file_format!r}")
    namespace = _absolute_uri(namespace, namespace=True)
    doc = sbol3.Document()
    parents = {}
    placements = {}
    features: dict[_Endpoint, sbol3.SubComponent] = {}
    references: dict[_Endpoint, str] = {}
    molecule_types: dict[_Endpoint, MoleculeType] = {}
    definition_types: dict[str, str] = {}

    if assembly is not None:
        root = _component(
            namespace, _id("assembly", assembly), assembly, sbol3.SBO_FUNCTIONAL_ENTITY
        )
        doc.add(root)
    else:
        root = None

    for owner, components in members.items():
        parent = _component(
            namespace, _id("owner", owner), owner, sbol3.SBO_FUNCTIONAL_ENTITY
        )
        doc.add(parent)
        parents[owner] = parent
        if root is not None:
            placement = _named(sbol3.SubComponent(parent), _id("member", owner))
            root.features.append(placement)
            placements[owner] = placement
        for molecule in components:
            endpoint = owner, molecule.id
            kind = types.get(endpoint) or _molecule_type(molecule)
            if kind is None:
                raise ValueError(f"{owner}: no SBOL molecule type for {molecule.id!r}")
            molecule_types[endpoint] = kind
            roles = molecule.sbol_roles if isinstance(molecule, Molecule) else ()
            ref = molecule.sbol_uri if isinstance(molecule, Molecule) else None
            if ref is not None:
                if roles:
                    raise ValueError(
                        f"{owner}: SBOL roles require a local definition for {molecule.id!r}"
                    )
                instance = _absolute_uri(ref, namespace=False)
                references[endpoint] = instance
            else:
                instance = _component(
                    namespace,
                    _id("molecule", owner, molecule.id),
                    molecule.id,
                    _TYPES[kind],
                    roles=roles,
                )
                doc.add(instance)
                definition_types[instance.identity] = _TYPES[kind]
            feature = _named(
                sbol3.SubComponent(instance, name=molecule.id),
                _id("feature", molecule.id),
            )
            parent.features.append(feature)
            features[endpoint] = feature

    for endpoint, ref in references.items():
        if ref.startswith(namespace + "/"):
            if ref not in definition_types:
                raise ValueError(f"unresolved local SBOL component reference {ref!r}")
            if definition_types[ref] != _TYPES[molecule_types[endpoint]]:
                raise ValueError(
                    f"SBOL component reference {ref!r} has the wrong molecule type"
                )

    for owner, order in layouts.items():
        parent = parents[owner]
        for before, after in pairwise(order):
            constraint = sbol3.Constraint(
                sbol3.SBOL_PRECEDES, features[owner, before], features[owner, after]
            )
            parent.constraints.append(_named(constraint, _id("order", before, after)))

    cross_references: dict[_Endpoint, sbol3.ComponentReference] = {}
    seen = set()
    for edge in interactions:
        transport = edge.kind == "transport"
        parent = root if transport else parents[edge.owner]
        if parent is None:
            raise ValueError("transport requires an assembly")
        allowed = _ENDPOINT_TYPES.get(edge.kind)
        if allowed is not None and (
            edge.source is None
            or edge.target is None
            or molecule_types[edge.source] not in allowed[0]
            or molecule_types[edge.target] not in allowed[1]
        ):
            raise ValueError(
                f"unsupported SBOL {edge.kind} participants for {edge.declaration!r}"
            )
        kind, source_role, target_role = _INTERACTIONS[edge.kind]
        participants = []
        for participant, role in (
            (edge.source, source_role),
            (edge.target, target_role),
        ):
            if participant is None:
                continue
            assert role is not None
            feature = features[participant]
            if transport:
                if participant not in cross_references:
                    cross_reference = sbol3.ComponentReference(
                        in_child_of=placements[participant[0]], refers_to=feature
                    )
                    parent.features.append(
                        _named(cross_reference, _id("pool", *participant))
                    )
                    cross_references[participant] = cross_reference
                feature = cross_references[participant]
            participation = sbol3.Participation(role, feature)
            participants.append(_named(participation, _id("role", role)))
        endpoints = [part[1] for part in (edge.source, edge.target) if part is not None]
        display_id = _id("interaction", *edge.declaration, edge.kind, *endpoints)
        key = parent.identity, display_id
        if key in seen:
            raise ValueError(
                f"duplicate SBOL interaction for {edge.owner!r} {edge.declaration!r}"
            )
        seen.add(key)
        interaction = sbol3.Interaction(
            kind, name=edge.kind, participations=participants
        )
        parent.interactions.append(_named(interaction, display_id))

    issues = doc.validate()
    if issues:
        messages = "; ".join(
            item.message for item in (*issues.errors, *issues.warnings)
        )
        raise ValueError(f"SBOL3 validation failed: {messages}")
    if path is not None:
        _write_atomic(Path(path), doc.write_string(_FORMATS[file_format]))
    return doc


def _write_atomic(path: Path, payload: str) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _genetic_document(
    network: GeneticNetwork,
    namespace: str,
    owner_id: str | None,
    path: str | PathLike[str] | None,
    file_format: str,
) -> sbol3.Document:
    owner, interactions = _network_topology(network, owner_id)
    return _export(
        namespace=namespace,
        assembly=None,
        members={owner: network.molecules},
        interactions=interactions,
        types={},
        layouts={},
        path=path,
        file_format=file_format,
    )


def _genomic_document(
    network: GenomicNetwork,
    namespace: str,
    path: str | PathLike[str] | None,
    file_format: str,
) -> sbol3.Document:
    members = network._members()
    interactions, types = network._interactions(members)
    return _export(
        namespace=namespace,
        assembly=network.sample.design_id,
        members=members,
        interactions=interactions,
        types=types,
        layouts=network.layouts,
        path=path,
        file_format=file_format,
    )
