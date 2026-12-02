# P06 installation and compatibility gate

The [ratified matrix](../../spec/compatibility/compatibility-matrix.json)
drives execution and readback in the [Ubuntu workflow](../../.github/workflows/p06-compatibility.yml).
Each producer job uses a clean native language environment. Reader jobs
consume the original exchange files using their own fresh installations.
The smoke checks cover matrix entries, native unsupported versions and
profiles, and the two unsupported readback directions.

From the checkout revision under review, prepare both distributions with the
pinned toolchains. If dependency files and registries are staged, run the
commands with `UV_OFFLINE=true` and `JULIA_PKG_OFFLINE=true`.

```sh
work=$(mktemp -d)
bash conformance/compatibility/install.sh python "$work/python"
bash conformance/compatibility/install.sh julia "$work/julia"

python_bin="$work/python/venv/bin/python"
archive="$work/julia/source"
export JULIA_DEPOT_PATH="${JULIA_DEPOT_PATH:-$work/julia/depot}"
export JULIA_LOAD_PATH='@:@stdlib' JULIA_PKG_OFFLINE=true
for mode in produce read; do
    "$python_bin" -I conformance/compatibility/python_checks.py "$mode" "$work/exchange"
    julia --startup-file=no --project="$archive/conformance/julia_ode" \
        conformance/compatibility/julia_checks.jl "$mode" "$work/exchange" "$archive"
done
```

Independent numerical and statistical conformance remains in the existing
profile workflows cited in the matrix.
