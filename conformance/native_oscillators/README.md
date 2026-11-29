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

The matrix records the accepted SciML setting of `1_000_000`. Supplemental
checks capture Tsit5 and Rodas5P runs with budgets of `137` and
`9007199254740993`. Both installed readers preserve their exact manifests
and the verifier checks that all four records share the baseline FIR identity.

The CI evidence includes native records and readback receipts, method options,
all 84 numerical outcomes, native Jacobians, the corruption control and the
revision-bound inventory. The gate runs the public example commands for the
two primary cases and three controls in both installed runtimes. It verifies
each source-linked FIR, record and CSV sample and applies the accepted
baseline comparisons. The demonstration bundle contains full-grid CSVs and
provenance, full-horizon and detail plots, both ring diagrams, cycle summaries
and weighted-inventory summaries. Plotting uses the optional oscillator
environment.

## Reproduce

Install Python 3.12, uv and Julia 1.10.13. Use a clean Git checkout containing
both native implementations and this integration gate. From the repository
root, use the shared command to download the pinned P09 archive from the
versioned release and verify it against the accepted catalog. Run the
installation commands in fresh directories.

```sh
python3 scripts/download_p09_reference.py /tmp/fenix-p09-study.zip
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
