"""Local SBOL Visual assets shared by the molecular and DNA views."""

from __future__ import annotations

from base64 import b64encode
from functools import cache
from pathlib import Path

from ._definitions import MolecularComponent, Molecule, MoleculeType

_DIRECTORY = Path(__file__).with_name("glyphs").resolve()
_SPECIES = {
    MoleculeType.DNA: "dsNA",
    MoleculeType.RNA: "ssNA",
    MoleculeType.PROTEIN: "protein",
    MoleculeType.CHEMICAL: "simple-chemical-hexagon",
    MoleculeType.COMPLEX: "complex-sbgn",
}
_SEQUENCE = {"0000167": "promoter", "0000316": "cds", "0000141": "terminator"}
_SO_PREFIXES = (
    "https://identifiers.org/SO:",
    "http://identifiers.org/SO:",
    "http://purl.obolibrary.org/obo/SO_",
    "https://purl.obolibrary.org/obo/SO_",
)


def _sequence_glyph(component: MolecularComponent) -> str | None:
    if isinstance(component, Molecule):
        matches = {
            _SEQUENCE[code]
            for role in component.sbol_roles
            for prefix in _SO_PREFIXES
            if role.startswith(prefix)
            and (code := role.removeprefix(prefix)) in _SEQUENCE
        }
        if len(matches) == 1:
            return matches.pop()
    return None


def _glyph(component: MolecularComponent, kind: MoleculeType | None) -> str | None:
    if kind is None:
        return None
    feature = _sequence_glyph(component) if kind is MoleculeType.DNA else None
    return feature or _SPECIES[kind]


def _glyph_path(glyph: str) -> Path:
    return _DIRECTORY / f"{glyph}.svg"


@cache
def _glyph_uri(glyph: str) -> str:
    return "data:image/svg+xml;base64," + b64encode(
        _glyph_path(glyph).read_bytes()
    ).decode("ascii")
