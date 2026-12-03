# FENIX Python notebooks

## M0 biological authoring

- [Authoring GFP production and decay](m0_gfp_authoring.ipynb) defines a strain,
  sets the baseline conditions, runs an assay, and inspects the native records.
- [One GFP strain, two conditions](m0_gfp_conditions.ipynb) reuses the strain in
  two independent assays and checks both against the approved numerical references.

## Circuit dynamics

- [Single-cell circuits](single_cell_circuits.ipynb) authors the repressilator
  from DNA, RNA and protein functions. It draws the molecular and strain graphs,
  runs the fixed-volume Experiment and exports validated SBOL3. Later sections
  examine reference SSA trajectories and a toggle switch.
- [Community oscillators](community_oscillators.ipynb) authors three strains,
  one NOT gate per strain, a shared medium and signal transport. The strain
  graphs follow those declarations. The fixed-population Experiment plots
  intracellular counts per representative cell and medium totals separately.
  The notebook exports validated SBOL3 before the phase and balance analyses.

The circuit walkthroughs use embedded SBOL Visual glyphs and the built-in
Experiment time-series and sampled-range plots. The state-level figures and
advanced analyses are saved alongside them. The SBOL3
documents and committed FENIX sources are written under
`artifacts/notebooks/single-cell/` and `artifacts/notebooks/three-strain/`. Run from a FENIX
checkout so the notebooks can read the accepted source documents and independent
P09 equations. The lock resolves the repository's Python package by local path
and pins the external Python dependencies.

## Open or run

To rerun a circuit notebook, install Graphviz and confirm that
`dot -V` runs in the environment that launches Jupyter. Use `brew install graphviz`
on macOS or `sudo apt install graphviz` on Debian and Ubuntu. See the
[Graphviz installation instructions](https://graphviz.org/download/) for other platforms.

From the repository root, prepare the Python 3.12 environment with uv. This
initial step can fetch dependencies.

```sh
uv sync --project examples/notebooks --python 3.12 --locked
```

After switching to a checkout with authoring API changes, refresh the local
FENIX install. In VS Code, select `examples/notebooks/.venv/bin/python` and
start a fresh kernel.

```sh
uv sync --project examples/notebooks --python 3.12 --locked --reinstall-package fenix-bio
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
