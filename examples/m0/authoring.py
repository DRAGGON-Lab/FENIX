"""Run the M0 GFP production–decay baseline with an installed fenix package."""

import argparse

from fenix.authoring import (
    Assay,
    Chassis,
    Conditions,
    ConstitutiveProduction,
    FirstOrderDecay,
    Function,
    GeneticNetwork,
    Metabolism,
    MolecularComponent,
    NoGrowth,
    Observation,
    PortRef,
    PortSpec,
    Sample,
    Simulation,
    Strain,
)
from fenix.bioir import ExperimentDocument, ParameterAssignment, Quantity


def build_assay(method: str = "DOP853") -> Assay:
    amount = PortRef("cell", "GFP", "amount")
    gfp = MolecularComponent(
        "GFP",
        compartment="cell",
        ports=(PortSpec("amount", kind="molecular_count"),),
        functions=(
            Function(
                "production",
                model=ConstitutiveProduction(parameter_id="alpha"),
                outputs=(amount,),
            ),
            Function(
                "decay", model=FirstOrderDecay(parameter_id="beta"), inputs=(amount,)
            ),
        ),
        initial_count=Quantity(value=5.0, unit="molecule"),
    )
    strain = Strain(
        "cell",
        genetic_network=GeneticNetwork("reporter", components=(gfp,)),
        chassis=Chassis(
            name="GFP chassis",
            cell_volume=Quantity(value=1e-15, unit="L"),
            metabolism=Metabolism(growth_law=NoGrowth()),
        ),
    )
    sample = Sample.from_strain(
        "ode_baseline-five",
        strain,
        Conditions(
            parameter_assignments=(
                ParameterAssignment(
                    parameter="alpha", quantity=Quantity(value=10.0, unit="molecule/s")
                ),
                ParameterAssignment(
                    parameter="beta", quantity=Quantity(value=0.1, unit="1/s")
                ),
            ),
        ),
        profile="m0",
        design_id="production_decay_GFP",
        design_revision=1,
    )
    return Assay(
        "gfp",
        samples=(sample,),
        observations=(Observation("amount", target=strain.port("GFP")),),
        simulation=Simulation(
            times=(0.0, 1.0, 10.0, 100.0),
            backend="scipy",
            method=method,
            rtol=1e-10,
            atol=1e-12,
            max_step=1.0,
            max_nfev=100000,
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=("DOP853", "Radau"), default="DOP853")
    assay = build_assay(parser.parse_args().method)
    for measurement in assay.run():
        print(
            f"{measurement.time_s:6g} s  {measurement.observable_id}: {measurement.value:.9g} {measurement.unit}"
        )

    run = assay.last_run
    assert run is not None
    sample_id = assay.samples[0].id
    experiment = run.experiments[sample_id]
    assert isinstance(experiment, ExperimentDocument)
    print(f"Design      {experiment.source_design.digest}")
    print(f"Experiment  {experiment.digest}")
    print(f"FIR         {run.firs[sample_id].digest}")


if __name__ == "__main__":
    main()
