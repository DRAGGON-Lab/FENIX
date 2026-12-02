# FENIX Python notebooks

## M0 biological authoring

- [Authoring GFP production and decay](m0_gfp_authoring.ipynb) defines a strain,
  sets the baseline conditions, runs an assay, and inspects the native records.
- [One GFP strain, two conditions](m0_gfp_conditions.ipynb) reuses the strain in
  two independent assays and checks both against the approved numerical references.

## Circuit dynamics

- [Single-cell circuits](single_cell_circuits.ipynb) follows a toggle switch
  from both basins and compares a native repressilator ODE with four seeded
  reference SSA trajectories.
- [Community oscillators](community_oscillators.ipynb) tracks expression, phase
  and signal balance in a native three-strain repressilator and explores a
  reference well-mixed delay oscillator.

The figures and numerical checks are saved in the notebooks. The P10 cells
declare components, regulatory links, rates and initial conditions in Python,
then commit the Design and Experiment with the public FENIX API. Each notebook
shows the rate equations before execution. Run from a FENIX checkout to compare
the authored sources and compiled FIR against the accepted examples and the
Python equations against the independent P09 field.

The lock resolves the repository's Python package by local path and pins the
external Python dependencies.

## Open or run

From the repository root, prepare the Python 3.12 environment with uv. This
initial step can fetch dependencies.

```sh
uv sync --project examples/notebooks --python 3.12 --locked
```

Launch JupyterLab from the notebook directory so imports resolve beside the
notebooks.

```sh
(cd examples/notebooks && uv run --locked --offline jupyter lab)
```

For headless verification, run the following from the repository root. The
runner validates the saved outputs and executes each notebook in a fresh kernel.
Pass `--write` to refresh the embedded outputs. The P10 cells save their source
documents, FIR, result and manifest to an automatically cleaned temporary
directory. The notebooks link to the publications for source review.

```sh
uv run --project examples/notebooks --locked --offline python examples/notebooks/execute.py
```

To run just the authoring examples:

```sh
uv run --project examples/notebooks --locked --offline python examples/notebooks/execute.py \
  --notebook m0_gfp_authoring --notebook m0_gfp_conditions
```

To enforce offline execution, run the prepared interpreter and verifier under
an operating-system restriction that permits loopback and blocks external
connections. Jupyter uses loopback for the kernel. On macOS:

```sh
sandbox-exec -p '(version 1)
  (allow default)
  (deny network*)
  (allow network-bind (local ip "localhost:*"))
  (allow network-inbound (local ip "localhost:*"))
  (allow network-outbound (remote ip "localhost:*"))' \
  examples/notebooks/.venv/bin/python examples/notebooks/execute.py
```

On Linux with unprivileged network namespaces enabled:

```sh
unshare --user --map-root-user --net sh -c '
  ip link set lo up &&
  examples/notebooks/.venv/bin/python examples/notebooks/execute.py
'
```

The toggle, direct SSA and delay runs are notebook references. The native ODE
scope is documented in the [P10 acceptance packet](../../docs/verification/p10-native-integration.md).
