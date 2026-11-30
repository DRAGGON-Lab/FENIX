"""Project one representative-cell strain into the native M0 documents."""

from __future__ import annotations

from collections.abc import Sequence

from .. import bioir
from ._definitions import (
    ConstitutiveProduction,
    FirstOrderDecay,
    MolecularComponent,
    NoGrowth,
    Observation,
    PortRef,
    Sample,
    Strain,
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
        raise TypeError("expected an owner-scoped PortRef")
    if ref.owner_id != strain.id or ref.component_id != component.id:
        raise ValueError(f"port {ref!r} must target {strain.id}/{component.id}")
    if len(component.ports) != 1 or component.ports[0].id != ref.port_id:
        raise ValueError(f"unresolved M0 amount port {ref!r}")
    return bioir.PortReference(species=ref.component_id, port=ref.port_id)


def commit_design(sample: Sample) -> bioir.DesignDocument:
    """Commit the exact native M0 Design projected from the sample's strain."""
    if sample.profile != "m0":
        raise ValueError("sample profile must be 'm0'")
    strain = sample.strain
    chassis = strain.chassis
    if type(chassis.metabolism.growth_law) is not NoGrowth:
        raise ValueError("M0 requires NoGrowth()")
    for field, value in (
        ("expression_capacity", chassis.metabolism.expression_capacity),
        ("mass_per_cell", chassis.mass_per_cell),
        ("permeability", strain.permeability),
        ("removal_rate", strain.removal_rate),
    ):
        if value is not None:
            raise ValueError(f"M0 does not support {field}")

    component = _component(sample)
    if component.compartment != strain.id:
        raise ValueError(f"M0 component compartment must be {strain.id!r}")
    ports = tuple(bioir.Port(id=port.id, kind=port.kind) for port in component.ports)
    species = bioir.Species(
        id=component.id, compartment=component.compartment, ports=ports
    )
    parameters = []
    functions = []
    for function in component.functions:
        model = function.model
        if type(model) is ConstitutiveProduction:
            kind, unit = "constitutive_production", "molecule/s"
            if function.inputs or len(function.outputs) != 1:
                raise ValueError(f"{function.id!r} requires one output and no inputs")
            ref = function.outputs[0]
        elif type(model) is FirstOrderDecay:
            kind, unit = "first_order_decay", "1/s"
            if function.outputs or len(function.inputs) != 1:
                raise ValueError(f"{function.id!r} requires one input and no outputs")
            ref = function.inputs[0]
        else:
            raise ValueError(f"unsupported M0 model for function {function.id!r}")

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
