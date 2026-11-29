# Installed P10 oscillator conformance

The [ratification record](../../docs/verification/p10-ratification.md) defines
the two closed oscillator templates and their numerical gates. This workflow
installs the runtime-only Python wheel and the Julia source archive in a
dedicated depot, checks both load paths, and runs with networking disabled
after installation and reference download. The older
[strict study](../oscillators/p10/README.md) retains its own receipt and input
identity.

The gate checks all 81 catalog witnesses at their registered stages. Native
witnesses run in both installed implementations. The two legacy readers,
strict study controls, and independent reference illustrations retain their
own checks. Canonical, permuted and renamed sources compare with the fixed
model and identity bytes. Both backends also check that a standalone-valid
parameter mutation changes identity and that producer verification rejects
stale source correspondence.

Each installed public API authors, compiles and captures 42 runs. Each peer
reads all 42 captures, preserving the result and manifest bytes. Receipts bind
the exact supplied sources, model bytes, identity, result and manifest.
Instrumentation delegates to the production compiler and solver during
capture and guards against solver entry during readback. The numerical gate
maps verified result columns by FIR state ID before comparing samples, cycles
and weighted inventories to the pinned P09 references. Both actual solver
Jacobian callbacks are evaluated at both asymmetric probes and compared with
the independent Decimal reference. A rehashed change to a real captured
sample passes source-linked readback and fails the trajectory comparison.

The CI evidence includes all native records and readback receipts, method
options, the 84 numerical outcomes, both native Jacobian matrices with
entrywise comparison summaries, the corruption control and a revision-bound
inventory. The demonstrations export full-grid CSVs and provenance for the two
primary examples and three controls. SVG renders show both ring structures,
mRNA and proteins, intracellular and extracellular signals, and control
trajectories. The cycle and weighted-inventory summaries are CSV files.
Plotting dependencies live only in the optional oscillator environment.

## Reproduce

Install Python 3.12, uv and Julia 1.10.13. Use a clean Git checkout containing
both native implementations and this integration gate. Download the [pinned
P09 archive](https://github.com/DRAGGON-Lab/FENIX/actions/runs/45906236546/artifacts/15156939979)
to `/tmp/fenix-p09-study.zip`. From the repository root, run the following
installation commands in fresh directories.

```sh
uv sync --project packages/python --locked
uv sync --project conformance/oscillators --locked
uv build --project packages/python --wheel --out-dir /tmp/fenix-p10-dist
uv venv --python 3.12 /tmp/fenix-p10-wheel
uv export --project packages/python --locked --no-dev --no-emit-project -o /tmp/fenix-p10-runtime.txt
uv pip install --python /tmp/fenix-p10-wheel/bin/python --require-hashes -r /tmp/fenix-p10-runtime.txt
uv pip install --python /tmp/fenix-p10-wheel/bin/python --no-deps /tmp/fenix-p10-dist/*.whl
mkdir /tmp/fenix-p10-julia
git archive HEAD packages/julia conformance/julia_ode | tar -x -C /tmp/fenix-p10-julia
JULIA_DEPOT_PATH=/tmp/fenix-p10-depot JULIA_LOAD_PATH='@:@stdlib' julia --startup-file=no \
  --project=/tmp/fenix-p10-julia/conformance/julia_ode -e 'using Pkg; Pkg.instantiate()'
```

Run the gate with the installed executables. The
[CI workflow](../../.github/workflows/native-oscillator-integration.yml)
runs this script in an isolated Linux network namespace.

```sh
JULIA_DEPOT_PATH=/tmp/fenix-p10-depot bash conformance/native_oscillators/run.sh \
  /tmp/fenix-p10-wheel/bin/python "$(command -v julia)" /tmp/fenix-p10-julia \
  "$PWD/packages/python/.venv/bin/python" "$PWD/conformance/oscillators/.venv/bin/python" \
  /tmp/fenix-p09-study.zip "$PWD/artifacts/p10-native"
```
