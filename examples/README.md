# Native M0 examples

[production_decay.py](m0/production_decay.py) and
[production_decay.jl](m0/production_decay.jl) independently author the same
immutable GFP Design and Experiment, compile mathematical FIR, run a supported
ODE method, save the artifacts, and verify the saved source/result readback.
They use public APIs and runtime dependencies only; neither script reads
repository fixtures or calls the other language.

The two cases use exact inputs and grids from the approved
[production–decay oracle](../conformance/production_decay/README.md):

| Case | Production (molecule/s) | Decay (1/s) | Initial count (molecule) | Sample times (s) |
| --- | ---: | ---: | ---: | --- |
| `baseline-five` | 10 | 0.1 | 5 | 0, 1, 10, 100 |
| `linear-production` | 2 | 0 | 0.5 | 0, 0.5, 1, 10 |

Counts are expected intracellular counts per representative cell. The example
cell volume is explicitly 1e-15 L; no concentration conversion is performed.

From the repository root, after installing the environments documented in the
[development workflow](../docs/DEVELOPMENT_WORKFLOW.md):

```sh
uv run --project packages/python --locked --offline python examples/m0/production_decay.py --case baseline-five --method DOP853 --output-dir artifacts/example-python
JULIA_PKG_OFFLINE=true julia --project=conformance/julia_ode examples/m0/production_decay.jl --case baseline-five --method Tsit5 --output-dir artifacts/example-julia
```

Python also supports `Radau`; Julia also supports `Rodas5P`. Both use rtol=1e-10,
atol=1e-12, maximum step 1 s and an RHS evaluation budget of 100000. Change
`--case` to `linear-production` for the approved zero-decay scenario. The explicit
`--output-dir` is required; rerunning replaces files in that destination.

Each destination contains committed `design.json` and `experiment.json`, their
canonical content bytes, `fir.json`, canonical model and identity-preimage bytes,
`result.json`, `manifest.json`, and a checksum/source/package-location summary.
The scripts reload the saved source and result files using the native APIs.
The alpha verifier checks the independently approved reference values; example
outputs themselves are observations, never replacement golden fixtures.

Python reads the Python backend profile; Julia reads both approved backend
profiles. Identical FIR mathematical identity is required, while independent
result digests and numerical trajectories need not be identical. These bounded
examples establish neither biological predictive validity nor authenticated
execution. Alpha/release acceptance remains a separate human decision.

The scripts can also be copied outside the checkout and run using an installed
Python wheel or Julia package. They do not alter `sys.path` or `LOAD_PATH` to
locate FENIX. Fresh-install proofs and performance receipts are part of #30's
alpha evidence; package names and versions remain provisional under P06.

## Source revision and readback workflow

[source_revisions.py](m0/source_revisions.py) and
[source_revisions.jl](m0/source_revisions.jl) reuse the paired example builders to
show a distinction that matters when comparing runs: exact biological source
identity and mathematical FIR identity have different boundaries.

The workflow annotates sources without changing identity, advances both source
revisions, reverses parameter/function declarations, and changes the explicitly
represented M0 cell volume from 1e-15 to 2e-15 L. These source changes preserve
this M0 count-space mathematics and all approved numerical expectations. Both
originals remain immutable. Each source pair is compiled, executed, saved and
reloaded independently. A shared FIR digest never permits substituting the
other pair when checking a producer or reading its results.

```sh
uv run --project packages/python --locked --offline python examples/m0/source_revisions.py --case baseline-five --method DOP853 --output-dir artifacts/revisions-python
JULIA_PKG_OFFLINE=true julia --project=conformance/julia_ode examples/m0/source_revisions.jl --case baseline-five --method Tsit5 --output-dir artifacts/revisions-julia
```

Use a new output directory. The `original/` and `revised/` subdirectories each
contain the same artifact inventory as the basic example. The top-level
`summary.json` records both source identities, the shared FIR digest and seven
required rejection controls. When both revision and digest differ, either of
the mismatched revision/digest fields on either exact source is a valid diagnostic;
no source- or field-order guarantee is added:


- Changed content without a revision increase.
- An old Experiment resolved against the new Design.
- Old FIR provenance checked against new sources.
- Either run record read against the other source revision.
- Changed result bytes with the original output checksum.
- Changed manifest bytes with a caller-supplied trusted manifest checksum.

The last two controls append JSON whitespace: valid JSON formatting still
changes exact transport bytes. Without a trusted manifest checksum, harmless
manifest formatting remains readable; source and result checks still apply.
Metadata annotations remain compatible with records bound to the same content.

Both existing cases and all four methods run from installed Python wheels and
Julia source archives in CI. The independent alpha verifier checks every saved
source/model identity, producer mapping, manifest/result and P04 sample bound;
it never imports the native packages. This extends regression coverage without
changing the previously accepted alpha revision or adding a supported profile.
Copy each workflow with its companion `production_decay` file to run outside
the checkout. These consistency checks do not establish authenticated execution.

## Python notebooks

The [M0 GFP notebooks](notebooks/README.md#m0-biological-authoring) show how to
declare a strain with `fenix.authoring` and reuse it across independent assays.

The [Python circuit notebooks](notebooks/README.md) include rendered diagrams,
trajectories and equilibrium analyses for the two accepted P10 ODE templates,
a reference toggle ODE, a reference nonlinear SSA and a reference delay model.

## Export the single-cell repressilator to MicroSimulator

The [exporter](export_repressilator.py) converts a committed P10 single-cell
Design and its exact Experiment to a self-contained MicroSimulator Run JSON.
The [handoff notebook](notebooks/repressilator_microsimulator.ipynb) builds and
draws the regulatory network with FENIX, compares two assay conditions, and
exports both Runs.
The following pair matches the [single-cell circuit notebook](notebooks/single_cell_circuits.ipynb).
From the FENIX root, with the locked Python environment installed, run:

```sh
uv run --project packages/python --locked --offline python examples/export_repressilator.py \
  spec/oscillators/examples/single-cell/design.json \
  spec/oscillators/examples/single-cell/experiment.json \
  --output repressilator.run.json
```

The output path must be new. Open the JSON in the MicroSimulator desktop app,
or use its CLI from the MicroSimulator environment:

```sh
microsimulator validate /path/to/repressilator.run.json
microsimulator run --definition /path/to/repressilator.run.json
```

The Run advances one stationary cell on CPU for 40,000 seconds at 1/64-second
steps and writes `repressilator.checkpoint.json` alongside the Run. Override the
checkpoint path with the MicroSimulator CLI's `--output` flag. The optional
`spec.model.spec.extensions.FENIX_p10_export` metadata maps FIR states to the
source species names and observable IDs to FIR states. Multiply a reported
species concentration by `conversion_volume_um3` to recover FENIX counts.
See the [CPU verification report](../docs/verification/p10-microsimulator-export.md)
for the independent trace comparison and reproduction commands.
