# FENIX

**Biomolecular and collective computation** — targeting independent native Python and Julia scientific libraries governed by shared language-neutral biological and mathematical contracts.

**Current implementation status:** Both independently installable packages implement the bounded M0 production–degradation path: immutable BioIR documents, native FIR compilation and P03 identity, native ODE execution, and P07 source-linked results/manifests. Python uses SciPy DOP853/Radau; Julia uses SciML Tsit5/Rodas5P. The independent native FIR gate (#28, PR #73) and PI-accepted ODE scientific gate (#29, PR #74) are merged. These gates cover approved references, not exhaustive validation or biological validity. The [bounded M0 repository alpha](docs/verification/m0-alpha/README.md) adds executable examples, installation proofs and benchmark receipts; the PI accepted this bounded repository alpha at revision `566ba94`. P06 version governance, registry publication, stronger provenance (#42) and generated-input investigation (#59) remain separate.

Both packages deliver the fixed-population, two-strain P08 sender–receiver profile.
The native implementations and independent integration gate merged at
`d923814`. The PI formally accepted the bounded profile at that revision,
including strict sensing-stage failure and completion evidence over the
accepted ten-case matrix. See the [EP-05 acceptance record](docs/verification/ep05-m1-acceptance.md) and
the runnable [Python](packages/python/README.md#bounded-m1-community-api)
and [Julia](packages/julia/README.md#bounded-m1-community-api) examples.

Both native packages also implement the bounded P10 single-cell and three-strain
repressilators. The examples author an immutable Design and Experiment, compile
the mathematical FIR, and export simulated trajectories with verified results
and execution provenance. The [P10 integration packet](docs/verification/p10-native-integration.md)
tracks independent verification and the PI acceptance gate for [#84](https://github.com/DRAGGON-Lab/FENIX/issues/84).

Both packages provide the bounded P05 direct SSA profiles. The installed
Python DOP853 bridge also accepts eligible unscheduled dual P05 FIR.
See the [P05 capability and replay evidence](docs/verification/p05-beta/README.md),
with runnable [Python](packages/python/README.md#restricted-direct-ssa-p05) and
[Julia](packages/julia/README.md#restricted-direct-ssa-p05) examples. The
[landed beta evidence](docs/verification/p05-beta/README.md#final-main-verification)
passed verification and is published. The PI accepted the
[bounded EP-06 scientific milestone](docs/verification/p05-beta/README.md#ep-06-pi-acceptance)
at evidence revision `e992c36`.

## Concept

- **BioIR Design:** immutable versioned biological constructs and hierarchies.
- **BioIR Experiment:** versioned contexts, exact design revision references, interventions and observations.
- **FIR:** immutable, backend-independent resolved mathematics. Python and Julia must independently compile the same canonical FIR payload and SHA-256 digest.
- **Execution:** Native ODE and restricted direct SSA through versioned, capability-checked profiles.
- **Evidence:** independent mathematical references, cross-language conformance, automatic provenance. Agreement alone does not prove biological validity.

Read [PRODUCT.md](PRODUCT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [AGENTS.md](AGENTS.md), the [development workflow](docs/DEVELOPMENT_WORKFLOW.md), and [approved decisions](docs/approved-decisions.md). The [agentic engineering audit](docs/AGENTIC_ENGINEERING_AUDIT.md) records the review against current Codex and Claude Code guidance.

## Repository map

`packages/python`: native M0/M1 documents, FIR compilation, ODE execution and source-linked results; `packages/julia`: native M0/M1 BioIR documents, FIR compilation, SciML ODE execution and source-linked results; `spec/`: ratified BioIR/FIR subsets and FIR canonicalization contract; `conformance/`: independent scientific fixtures; `examples/`: verified examples; `.github/`: independent package smoke CI.

## Development and smoke tests

Python 3.12+ with [uv](https://docs.astral.sh/uv/) (CI uses uv 0.11.29):

```sh
uv sync --project packages/python --locked
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests -v
```

Julia 1.10+ with native Pkg; [juliaup](https://github.com/JuliaLang/juliaup) manages runtime versions (CI and reference tooling use 1.10.13):

```sh
julia --project=packages/julia -e 'using Pkg; Pkg.instantiate(); Pkg.test()'
```

The [Julia reference environment](conformance/julia/README.md) has a committed manifest; the library resolves independently. Python development tools are locked in the package development group. Use `uv add --project packages/python --group dev <tool>` to change them, then commit both the manifest and lockfile.

Run the independent repository-harness checks before creating a PR:

```sh
uv run --project packages/python --locked --offline python scripts/check_repo.py
uv run --project packages/python --locked --offline python -m unittest discover -s scripts/tests -v
```

**These checks and the package smoke tests do not establish scientific correctness.** The language packages do not depend on each other. No Docker Compose, service backend or GUI is required for this library; any future container workflows require a specific reproducibility need.

## Delivery

- **M-1:** Ratified schemas, canonicalization ADR and independently reviewed reference fixtures.
- **M0:** Portable production/decay: both native compilers, identical FIR bytes/hash and analytically verified ODE.
- **M1:** Two-strain sender/receiver signaling and conservation.
- **M2:** Restricted direct SSA with statistical validation.
- **Stable core:** Supported-profile conformance, provenance, docs and independent installation.

Work in small reviewed PRs. **Scientific semantic changes, units, schemas, canonical hashes and golden references require human PI approval.** LOICA 2 is historical reference, not a compatibility target.

License: MIT.
