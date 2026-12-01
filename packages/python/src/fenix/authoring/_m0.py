"""Project one representative-cell strain into the native M0 documents."""

from __future__ import annotations

from collections.abc import Sequence

from .. import bioir
from ._definitions import (
    ConstitutiveProduction,
    FirstOrderDecay,
    MolecularComponent,
    Molecule,
    Observation,
    PortRef,
    Protein,
    Sample,
    Strain,
    _amount_ref,
    _component_owner,
    _require_fixed_strain,
    _scope_ref,
)


def _component(sample: Sample) -> MolecularComponent:
    components = sample.strain.genetic_network.components
    if len(components) != 1:
        raise ValueError("M0 requires exactly one molecular component")
    return components[0]


def _resolve(
    strain: Strain, component: MolecularComponent, ref: PortRef
) -> bioir.PortReference:
    if type(ref) is not PortRef:
        raise TypeError("expected a PortRef")
    ref = _scope_ref(ref, strain.id, "M0")
    if ref.component_id != component.id:
        raise ValueError(f"port {ref!r} must target {strain.id}/{component.id}")
    if ref.port_id != _amount_ref(component, "M0").port_id:
        raise ValueError(f"unresolved M0 amount port {ref!r}")
    return bioir.PortReference(species=ref.component_id, port=ref.port_id)


def commit_design(sample: Sample) -> bioir.DesignDocument:
    """Commit the exact native M0 Design projected from the sample's strain."""
    if sample.profile != "m0":
        raise ValueError("sample profile must be 'm0'")
    strain = sample.strain
    chassis = strain.chassis
    _require_fixed_strain(strain, "M0")

    component = _component(sample)
    if isinstance(component, Molecule) and not component.ports:
        raise ValueError(
            f"M0 does not support {component.type} molecule {component.id!r}"
        )
    if strain.role is not None or component.role is not None:
        raise ValueError("M0 does not support template roles")
    owner = _component_owner(component, strain.id)
    ports = tuple(
        bioir.Port(id=port.id, kind=port.kind)
        for port in component.ports
        if not isinstance(component, (Molecule, Protein)) or port.kind != "density_out"
    )
    species = bioir.Species(id=component.id, compartment=owner, ports=ports)
    parameters = []
    functions = []
    for function in component.functions:
        model = function.model
        if type(model) is ConstitutiveProduction:
            kind, unit = "constitutive_production", "molecule/s"
            if function.inputs or len(function.outputs) > 1:
                raise ValueError(f"{function.id!r} accepts one output and no inputs")
            binding = function.outputs
        elif type(model) is FirstOrderDecay:
            kind, unit = "first_order_decay", "1/s"
            if function.outputs or len(function.inputs) > 1:
                raise ValueError(f"{function.id!r} accepts one input and no outputs")
            binding = function.inputs
        else:
            raise ValueError(f"unsupported M0 model for function {function.id!r}")

        ref = binding[0] if binding else _amount_ref(component, function.id)
        target = _resolve(strain, component, ref)
        parameters.append(bioir.Parameter(id=model.parameter_id, unit=unit))
        functions.append(
            bioir.Function(
                id=function.id, kind=kind, target=target, parameter=model.parameter_id
            )
        )
    return bioir.DesignDocument(
        content=bioir.DesignContent(
            id=sample.design_id,
            revision=sample.design_revision,
            compartments=(bioir.Compartment(id=strain.id, volume=chassis.cell_volume),),
            species=(species,),
            parameters=tuple(parameters),
            functions=tuple(functions),
        )
    )


def commit_experiment(
    sample: Sample,
    *,
    design: bioir.DesignDocument,
    observations: Sequence[Observation] = (),
) -> bioir.ExperimentDocument:
    """Commit the scenario with the supplied, matching native Design as its source."""
    if type(design) is not bioir.DesignDocument:
        raise TypeError("expected a verified DesignDocument")
    projected = commit_design(sample)
    if design.reference != projected.reference:
        raise bioir.BioIRValidationError(
            "DESIGN_REFERENCE", "/design", "Design differs from the sample projection"
        )

    conditions = sample.conditions
    for field in ("extracellular", "compartment_totals", "populations"):
        if getattr(conditions, field):
            raise ValueError(f"M0 does not support {field}")
    if conditions.biomass is not None:
        raise ValueError("M0 does not support biomass")
    if sample.interventions:
        raise ValueError("M0 does not support interventions")

    component = _component(sample)
    counts = tuple(conditions.intracellular)
    if component.initial_count is not None:
        if any(count.species == component.id for count in counts):
            raise ValueError(f"duplicate initial count for {component.id!r}")
        counts += (
            bioir.InitialCount(species=component.id, quantity=component.initial_count),
        )
    return bioir.ExperimentDocument(
        source_design=design,
        content=bioir.ExperimentContent(
            id=sample.id,
            revision=sample.experiment_revision,
            design=design.reference,
            source_design=design.content,
            parameters=tuple(conditions.parameter_assignments),
            initial_counts=counts,
            observables=tuple(
                bioir.Observable(
                    id=observation.id,
                    target=_resolve(sample.strain, component, observation.target),
                )
                for observation in observations
            ),
            interventions=(),
        ),
    )
