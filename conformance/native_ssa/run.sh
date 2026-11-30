#!/usr/bin/env bash
set -euo pipefail

root=$(git rev-parse --show-toplevel)
cd "$root"
scripts="$root/conformance/native_ssa"
beta_scripts="$root/conformance/p05_beta"

stage() {
    local name=$1
    shift
    if "$@" >"$output/logs/$name.log" 2>&1; then
        printf 'PASS\n' >"$output/stages/$name"
        printf '%s PASS\n' "$name"
    else
        printf 'FAIL\n' >"$output/stages/$name"
        printf '%s FAIL\n' "$name" >&2
        cat "$output/logs/$name.log" >&2
        return 1
    fi
}

offline() {
    local failed=0
    export JULIA_DEPOT_PATH="$scratch/depot"
    export JULIA_PKG_OFFLINE=true
    export JULIA_LOAD_PATH='@:@stdlib'
    unset PYTHONPATH PYTHONHOME JULIA_PROJECT
    local wheel_python="$scratch/venv/bin/python"
    local archive="$scratch/source"
    local project="$archive/conformance/julia_ode"
    local -a jl=("$julia" --startup-file=no "--project=$project")
    local py_tests="$archive/packages/python/tests_native_ssa"
    local jl_tests="$archive/packages/julia/test_native_ssa"

    stage python-receipt "$wheel_python" -I "$scripts/python_checks.py" receipt "$output" || failed=1
    stage julia-receipt "${jl[@]}" "$scripts/julia_checks.jl" receipt "$output" "$archive" || failed=1
    stage python-witnesses env FENIX_SSA_WITNESSES="$output/python-witnesses.jsonl" \
        "$wheel_python" -I -m unittest discover -s "$py_tests" -v || failed=1
    stage julia-witnesses env FENIX_SSA_WITNESSES="$output/julia-witnesses.jsonl" \
        "${jl[@]}" "$jl_tests/runtests.jl" || failed=1
    stage python-study "$wheel_python" -I "$py_tests/study.py" "$output/python" "$revision" --export-inputs || failed=1
    stage julia-study "${jl[@]}" "$jl_tests/study.jl" "$output/julia" "$revision" --export-inputs || failed=1
    stage python-controls "$wheel_python" -I "$scripts/python_checks.py" controls "$output" || failed=1
    stage julia-controls "${jl[@]}" "$scripts/julia_checks.jl" controls "$output" "$archive" || failed=1
    stage mutation-preparation "$python" "$scripts/evidence.py" prepare "$output" || failed=1
    stage python-readback "$wheel_python" -I "$scripts/python_checks.py" read "$output" || failed=1
    stage julia-readback "${jl[@]}" "$scripts/julia_checks.jl" read "$output" "$archive" || failed=1
    stage statistics "$python" "$scripts/verify.py" compare "$output" || failed=1
    stage coverage "$python" "$scripts/evidence.py" coverage "$output" || failed=1
    stage lock-integrity check_locks || failed=1
    if [ "$beta" = 1 ] && [ "$failed" = 0 ]; then
        beta_offline "$wheel_python" "$archive" "$project" || failed=1
    fi
    return "$failed"
}

beta_offline() {
    local wheel_python=$1 archive=$2 project=$3
    local failed=0
    local plot_python="$scratch/plot/bin/python"
    export MPLCONFIGDIR="$scratch/matplotlib"
    stage beta-evidence-tests "$plot_python" -I -m unittest discover -s "$beta_scripts" -v || failed=1
    stage beta-ode-tests "$wheel_python" -I -m unittest discover \
        -s "$archive/packages/python/tests_native_p05_ode" -v || failed=1
    stage beta-ode-packet "$wheel_python" -I "$root/conformance/p05_python_ode/installed.py" \
        "$output/beta/ode-packet" --wheel "$output"/install/*.whl \
        --requirements "$output/install/python-runtime.txt" --revision "$revision" --tree "$tree" || failed=1
    stage beta-dual dual_examples "$wheel_python" "$archive" || failed=1
    if stage beta-replay "$python" "$beta_scripts/replay.py" "$output" "$wheel_python" "$julia" "$archive" "$project"; then
        stage beta-figures "$plot_python" -I "$beta_scripts/figures.py" "$output" || failed=1
    else
        failed=1
    fi
    if [ "$failed" = 0 ]; then
        stage beta-verify "$python" "$beta_scripts/bundle.py" verify "$output" || failed=1
    fi
    return "$failed"
}

dual_examples() {
    local wheel_python=$1 archive=$2 case_name
    mkdir "$output/beta/dual" || return
    for case_name in birth immigration-death competing-conversion; do
        "$wheel_python" -I "$archive/packages/python/examples/p05/dual_example.py" \
            "$case_name" "$output/beta/dual/$case_name" || return
    done
}

prepare_beta_plotting() {
    local project="$root/conformance/oscillators"
    cp "$project/uv.lock" "$output/install/plot.uv.lock" || return
    cp "$project/pyproject.toml" "$output/install/plot.pyproject.toml" || return
    UV_PROJECT_ENVIRONMENT="$scratch/plot" "$uv" sync --project "$project" --python "$python" --locked
}

prepare_beta_sources() {
    git archive "$revision" conformance/p05_beta conformance/p05_python_ode \
        conformance/native_ssa spec/execution/proposals/ADR-P05-Python-ODE.md \
        >"$output/install/beta-tools.tar" || return
    tar -xf "$output/install/beta-tools.tar" -C "$scratch/source"
}

check_locks() {
    local source="$scratch/source"
    cmp "$root/packages/python/uv.lock" "$source/packages/python/uv.lock" || return
    cmp "$root/conformance/julia_ode/Project.toml" "$source/conformance/julia_ode/Project.toml" || return
    cmp "$root/conformance/julia_ode/Manifest.toml" "$source/conformance/julia_ode/Manifest.toml"
}

prepare_sources() (
    set -e
    mkdir "$scratch/source"
    git archive "$revision" packages/python packages/julia conformance/julia_ode conformance/ssa \
        conformance/canonicalization/inputs/fir-standalone.input spec/community/examples \
        spec/oscillators/examples/three-strain >"$output/install/source.tar" || exit
    tar -xf "$output/install/source.tar" -C "$scratch/source" || exit
    check_locks || exit
    cp "$scratch/source/packages/python/uv.lock" "$output/install/python.uv.lock" || exit
    cp "$scratch/source/conformance/julia_ode/Project.toml" "$output/install/julia.Project.toml" || exit
    cp "$scratch/source/conformance/julia_ode/Manifest.toml" "$output/install/julia.Manifest.toml"
)

prepare_python() {
    local project="$scratch/source/packages/python"
    "$uv" --version || return
    "$python" --version || return
    "$uv" build --project "$project" --wheel --out-dir "$scratch/dist" || return
    cp "$scratch"/dist/*.whl "$output/install/" || return
    "$uv" venv --python "$python" "$scratch/venv" || return
    "$uv" export --project "$project" --locked --no-dev --no-emit-project \
        -o "$output/install/python-runtime.txt" || return
    "$uv" pip install --python "$scratch/venv/bin/python" --require-hashes \
        -r "$output/install/python-runtime.txt" || return
    "$uv" pip install --offline --python "$scratch/venv/bin/python" --no-deps \
        "$output"/install/*.whl || return
    "$uv" pip check --python "$scratch/venv/bin/python"
}

prepare_julia() {
    "$julia" --version || return
    # Loading Fenix during preparation resolves platform-specific lazy JLL artifacts.
    env JULIA_DEPOT_PATH="$scratch/depot" JULIA_PKG_PRECOMPILE_AUTO=0 JULIA_LOAD_PATH='@:@stdlib' \
        "$julia" --startup-file=no "--project=$scratch/source/conformance/julia_ode" \
        -e 'using Pkg; Pkg.instantiate(); using Fenix'
}

if [ "${1:-}" = --offline-worker ]; then
    output=$2
    scratch=$3
    python=$4
    julia=$5
    revision=$6
    tree=$7
    beta=$8
    offline
    exit
fi

beta=0
if [ "${1:-}" = --beta ]; then
    beta=1
    shift
fi
if [ "$#" -ne 1 ]; then
    echo "Usage: bash $0 [--beta] NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
if [ -n "$(git status --porcelain --untracked-files=normal)" ]; then
    echo "Use a clean checkout to bind the evidence to one commit and tree." >&2
    exit 2
fi
python=$(command -v "${FENIX_SSA_PYTHON:-python3.12}")
julia=$(command -v "${FENIX_SSA_JULIA:-julia}")
uv=$(command -v "${FENIX_SSA_UV:-uv}")
revision=$(git rev-parse HEAD)
tree=$(git rev-parse 'HEAD^{tree}')
output=$("$python" -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$1")
mkdir "$output"
mkdir "$output/logs" "$output/stages" "$output/install"
scratch=$(mktemp -d)
finalize() {
    local status=$?
    if ! "$python" "$scripts/evidence.py" inventory "$output" "$revision" "$tree"; then
        status=1
    fi
    if [ "$beta" = 1 ] && ! "$python" "$beta_scripts/bundle.py" inventory "$output"; then
        status=1
    fi
    rm -rf "$scratch"
    exit "$status"
}
trap finalize EXIT

for name in references sources python-install julia-install offline-execution python-receipt julia-receipt \
    python-witnesses julia-witnesses python-study julia-study python-controls julia-controls \
    mutation-preparation python-readback julia-readback statistics coverage lock-integrity; do
    printf 'NOT RUN\n' >"$output/stages/$name"
done
if [ "$beta" = 1 ]; then
    for name in beta-references beta-sources beta-plot-install beta-evidence-tests beta-ode-tests beta-ode-packet \
        beta-dual beta-replay beta-figures beta-verify; do
        printf 'NOT RUN\n' >"$output/stages/$name"
    done
    stage beta-references "$python" "$beta_scripts/bundle.py" references "$output"
fi
stage references "$python" "$scripts/verify.py" references "$output"
stage sources prepare_sources
if [ "$beta" = 1 ]; then
    stage beta-sources prepare_beta_sources
fi
failed=0
stage python-install prepare_python || failed=1
stage julia-install prepare_julia || failed=1
if [ "$beta" = 1 ]; then
    stage beta-plot-install prepare_beta_plotting || failed=1
fi
[ "$failed" -eq 0 ]

worker=(bash "$scripts/run.sh" --offline-worker "$output" "$scratch" "$python" "$julia" "$revision" "$tree" "$beta")
case "$(uname -s)" in
    Linux)
        stage offline-execution sudo unshare --net --setuid "$(id -u)" --setgid "$(id -g)" \
            env HOME="$HOME" PATH="$PATH" "${worker[@]}"
        ;;
    Darwin)
        stage offline-execution sandbox-exec -p '(version 1) (allow default) (deny network*)' "${worker[@]}"
        ;;
    *)
        echo "The installed matrix needs OS-level network isolation." >&2
        exit 2
        ;;
esac
