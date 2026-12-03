"""Immutable biological definitions for the bounded authoring adapters."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field, replace
from enum import StrEnum
from os import PathLike
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..bioir import InitialCount, ParameterAssignment, Quantity
from ._equations import (
    Decay,
    HillRepressed,
    HillTranscription,
    LinearWithDecay,
    Params,
    Symbol,
    Translation,
    _Expression,
)
from ._equations import PortRef as PortRef

if TYPE_CHECKING:
    import sbol3


def _is_absolute_sbol_uri(value: str) -> bool:
    if re.search(r'[\s<>{}"|\\^\x00-\x1f\x7f]|%(?![0-9a-fA-F]{2})', value):
        return False
    try:
        parts = urlsplit(value)
        # Accessing port detects malformed port declarations.
        _ = parts.port
    except ValueError:
        return False
    return bool(
        (parts.scheme in {"http", "https"} and parts.hostname)
        or (parts.scheme == "urn" and ":" in parts.path)
    )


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
    equation: (
        HillRepressed
        | LinearWithDecay
        | HillTranscription
        | Translation
        | Decay
        | Symbol
        | _Expression
        | None
    ) = None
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
    compartment: str | None
    ports: Sequence[PortSpec]
    functions: Sequence[Function] = ()
    initial_count: Quantity | None = None
    role: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ports", tuple(self.ports))
        object.__setattr__(self, "functions", tuple(self.functions))


_AMOUNT = PortSpec("amount", kind="molecular_count")
_DENSITY = PortSpec("density", kind="density_out")


class MoleculeType(StrEnum):
    DNA = "DNA"
    RNA = "RNA"
    PROTEIN = "protein"
    CHEMICAL = "chemical"
    COMPLEX = "complex"


@dataclass(frozen=True, slots=True)
class Molecule(MolecularComponent):
    """A named molecule with an optional reference to an SBOL Component."""

    type: MoleculeType = field(kw_only=True)
    sbol_uri: str | None = field(kw_only=True, default=None)
    sbol_roles: Sequence[str] = field(kw_only=True, default=())
    compartment: str | None = field(init=False, default=None)
    ports: Sequence[PortSpec] = field(init=False, default=())
    role: str | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        if not isinstance(self.type, MoleculeType):
            raise TypeError("Molecule.type requires a MoleculeType")
        if self.sbol_uri is not None and not isinstance(self.sbol_uri, str):
            raise TypeError("Molecule.sbol_uri requires a string")
        if isinstance(self.sbol_roles, (str, bytes)) or not isinstance(
            self.sbol_roles, Sequence
        ):
            raise TypeError(
                "Molecule.sbol_roles requires a sequence of absolute URI strings"
            )
        roles = tuple(self.sbol_roles)
        for role in roles:
            if not isinstance(role, str):
                raise TypeError("Molecule.sbol_roles requires absolute URI strings")
            if not _is_absolute_sbol_uri(role):
                raise ValueError(f"invalid absolute SBOL role URI {role!r}")
        if len(set(roles)) != len(roles):
            raise ValueError("Molecule.sbol_roles contains duplicate URIs")
        object.__setattr__(self, "sbol_roles", roles)
        if self.type is MoleculeType.RNA:
            object.__setattr__(self, "ports", (_AMOUNT,))
        elif self.type is MoleculeType.PROTEIN:
            object.__setattr__(self, "ports", (_AMOUNT, _DENSITY))
        MolecularComponent.__post_init__(self)

    @property
    def amount(self) -> PortRef:
        if _AMOUNT not in self.ports:
            raise AttributeError(f"{self.type} molecule {self.id!r} has no amount port")
        return PortRef(None, self.id, _AMOUNT.id)

    @property
    def density(self) -> PortRef:
        if _DENSITY not in self.ports:
            raise AttributeError(
                f"{self.type} molecule {self.id!r} has no density port"
            )
        return PortRef(None, self.id, _DENSITY.id)


@dataclass(frozen=True, slots=True)
class Transcript(MolecularComponent):
    compartment: str | None = field(init=False, default=None)
    ports: Sequence[PortSpec] = field(init=False, default=(_AMOUNT,))
    role: str | None = field(init=False, default=None)

    @property
    def amount(self) -> PortRef:
        return PortRef(None, self.id, _AMOUNT.id)


@dataclass(frozen=True, slots=True)
class Protein(MolecularComponent):
    compartment: str | None = field(init=False, default=None)
    ports: Sequence[PortSpec] = field(init=False, default=(_AMOUNT, _DENSITY))
    role: str | None = field(init=False, default=None)

    @property
    def amount(self) -> PortRef:
        return PortRef(None, self.id, _AMOUNT.id)

    @property
    def density(self) -> PortRef:
        return PortRef(None, self.id, _DENSITY.id)


@dataclass(frozen=True, slots=True, init=False)
class GeneticNetwork:
    id: str
    components: Sequence[MolecularComponent]

    def __init__(
        self,
        id: str,
        *,
        components: Sequence[MolecularComponent] | None = None,
        molecules: Sequence[MolecularComponent] | None = None,
    ) -> None:
        if components is not None and molecules is not None:
            raise TypeError("GeneticNetwork accepts either molecules or components")
        members = molecules if molecules is not None else components
        object.__setattr__(self, "id", id)
        object.__setattr__(
            self, "components", () if members is None else tuple(members)
        )

    @property
    def molecules(self) -> Sequence[MolecularComponent]:
        return self.components

    def to_dot(self, *, show_decay: bool = False, owner_id: str | None = None) -> str:
        """Describe this authoring network in Graphviz DOT."""
        from ._diagram import _to_dot

        return _to_dot(self, show_decay=show_decay, owner_id=owner_id)

    def draw(
        self,
        *,
        show_decay: bool = False,
        owner_id: str | None = None,
        path: str | PathLike[str] | None = None,
        glyphs: bool = False,
    ) -> NetworkDiagram:
        """Render a Jupyter-displayable SVG using the local Graphviz dot."""
        from ._diagram import _render, _to_dot

        dot = (
            _to_dot(self, show_decay=show_decay, owner_id=owner_id, glyphs=True)
            if glyphs
            else self.to_dot(show_decay=show_decay, owner_id=owner_id)
        )
        return _render(dot, path)

    def to_sbol(
        self,
        *,
        namespace: str,
        owner_id: str | None = None,
        path: str | PathLike[str] | None = None,
        file_format: str = "rdfxml",
    ) -> sbol3.Document:
        """Return a validated SBOL3 document for this molecular network."""
        from ._sbol import _genetic_document

        return _genetic_document(self, namespace, owner_id, path, file_format)


@dataclass(frozen=True, slots=True)
class NetworkDiagram:
    """An SVG rendering of a genetic network."""

    svg: str = field(repr=False)

    def _repr_svg_(self) -> str:
        return self.svg


class GeneticNetworkBuilder:
    """Register components before attaching functions that connect them."""

    def __init__(self, id: str) -> None:
        self.id = id
        self._components: dict[str, tuple[MolecularComponent, list[Function]]] = {}

    def add[Component: MolecularComponent](self, component: Component) -> Component:
        if component.id in self._components:
            raise ValueError(f"duplicate component ID {component.id!r}")
        self._components[component.id] = (component, list(component.functions))
        return component

    def add_function(self, component: MolecularComponent, function: Function) -> None:
        entry = self._components.get(component.id)
        if entry is None or entry[0] is not component:
            raise ValueError(f"component {component.id!r} is not registered")
        entry[1].append(function)

    def build(self) -> GeneticNetwork:
        return GeneticNetwork(
            self.id,
            components=[
                replace(component, functions=functions)
                for component, functions in self._components.values()
            ],
        )


def _component_owner(component: MolecularComponent, owner: str) -> str:
    if component.compartment == owner or (
        component.compartment is None
        and isinstance(component, (Molecule, Transcript, Protein))
    ):
        return owner
    raise ValueError(
        f"component {component.id!r} must be in its declared owner {owner!r}"
    )


def _scope_ref(ref: PortRef, owner: str, context: str) -> PortRef:
    if ref.owner_id is None:
        return PortRef(owner, ref.component_id, ref.port_id)
    if ref.owner_id != owner:
        raise ValueError(
            f"{context}: port owner {ref.owner_id!r} conflicts with containing "
            f"owner {owner!r}"
        )
    return ref


def _amount_ref(component: MolecularComponent, context: str) -> PortRef:
    amounts = [port.id for port in component.ports if port.kind == "molecular_count"]
    if len(amounts) != 1:
        raise ValueError(f"{context}: expected exactly one molecular_count port")
    return PortRef(None, component.id, amounts[0])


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
