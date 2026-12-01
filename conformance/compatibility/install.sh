#!/usr/bin/env bash
set -euo pipefail

language=${1:?expected python or julia}
prefix=${2:?expected absolute path for an isolated installation}
test ! -e "$prefix"
mkdir -p "$prefix/source"
case "$language" in
  python)
    git archive HEAD packages/python | tar -xf - -C "$prefix/source"
    uv build --project "$prefix/source/packages/python" --wheel --out-dir "$prefix/dist"
    uv export --project "$prefix/source/packages/python" --locked --no-dev --no-emit-project \
      --output-file "$prefix/runtime.txt"
    uv venv --python 3.12.13 "$prefix/venv"
    uv pip install --python "$prefix/venv/bin/python" --require-hashes -r "$prefix/runtime.txt"
    uv pip install --python "$prefix/venv/bin/python" --no-deps "$prefix"/dist/*.whl
    uv pip check --python "$prefix/venv/bin/python"
    ;;
  julia)
    git archive HEAD packages/julia conformance/julia_ode > "$prefix/source.tar"
    tar -xf "$prefix/source.tar" -C "$prefix/source"
    project="$prefix/source/conformance/julia_ode"
    JULIA_DEPOT_PATH="${JULIA_DEPOT_PATH:-$prefix/depot}" JULIA_LOAD_PATH='@:@stdlib' \
      julia --startup-file=no --project="$project" -e 'using Pkg; Pkg.instantiate(); using Fenix'
    cmp conformance/julia_ode/Manifest.toml "$project/Manifest.toml"
    ;;
  *)
    echo "Unknown language $language" >&2
    exit 2
    ;;
esac
