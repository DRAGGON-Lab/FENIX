#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 7 ]; then
    echo "Usage: bash $0 WHEEL_PYTHON JULIA JULIA_ARCHIVE CHECK_PYTHON PLOT_PYTHON P09_ZIP OUTPUT" >&2
    exit 2
fi

wheel_python=$1
julia=$2
archive=$3
check_python=$4
plot_python=$5
p09_zip=$6
output=$7
root=$(git rev-parse --show-toplevel)
revision=$(git rev-parse HEAD)
scripts="$root/conformance/native_oscillators"
catalog="$root/spec/oscillators/catalog"
sciml="$archive/conformance/julia_ode"

: "${JULIA_DEPOT_PATH:?set the dedicated installed Julia depot}"
export JULIA_PKG_OFFLINE=true
export JULIA_LOAD_PATH='@:@stdlib'
unset PYTHONPATH
for filename in Project.toml Manifest.toml; do
    cmp "$root/conformance/julia_ode/$filename" "$sciml/$filename"
done

"$wheel_python" -I -c 'from importlib.util import find_spec; assert find_spec("fenix.oscillators"); assert find_spec("jsonschema") is None'
"$check_python" "$scripts/prepare.py" "$output"
"$check_python" "$scripts/catalog.py" "$output"
"$check_python" "$root/conformance/oscillators/p10/test_strict.py" --report "$output/study-observations.json"
"$wheel_python" -I "$scripts/python_p10.py" catalog "$output" "$revision" --catalog "$catalog"
"$julia" --startup-file=no --project="$sciml" "$scripts/julia_p10.jl" catalog "$output" "$revision" "$archive" "$catalog"
"$wheel_python" -I "$scripts/python_p10.py" produce "$output" "$revision"
"$julia" --startup-file=no --project="$sciml" "$scripts/julia_p10.jl" produce "$output" "$revision" "$archive" "$catalog"
"$wheel_python" -I "$scripts/python_p10.py" read "$output" "$revision"
"$julia" --startup-file=no --project="$sciml" "$scripts/julia_p10.jl" read "$output" "$revision" "$archive" "$catalog"
"$wheel_python" -I "$scripts/python_p10.py" corrupt "$output" "$revision"
"$check_python" "$scripts/verify.py" "$output" "$revision" "$p09_zip"
"$plot_python" "$scripts/demonstrate.py" "$output" "$output/demonstrations"

mkdir "$output/julia-lock"
for filename in Project.toml Manifest.toml; do
    cmp "$root/conformance/julia_ode/$filename" "$sciml/$filename"
    cp "$sciml/$filename" "$output/julia-lock/"
done
if [ -n "${FENIX_INSTALL_FINGERPRINTS:-}" ]; then
    cp "$FENIX_INSTALL_FINGERPRINTS" "$output/install-sha256.txt"
fi
"$check_python" "$scripts/inventory.py" "$output" "$revision"
