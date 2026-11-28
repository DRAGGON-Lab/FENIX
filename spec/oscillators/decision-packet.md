# Proposed P10 decision packet

The approval target is the exact head and artifact inventory identified in the
review handoff on [draft #103](https://github.com/DRAGGON-Lab/FENIX/pull/103).
P10 proposes `0.3.0` wire and canonicalization identifiers and the two
oscillator-specific ODE profiles. This packet keeps the accepted P09 definitions,
references, investigation limits and receipts in their original scope.

## Review material

- [Proposed ADR](ADR-P10.md), [closed schemas](schemas/README.md),
  [literal catalog and byte checks](catalog/README.md), and [wire review
  matrix](wire-review-plan.md).
- [Recovered independent equation audit](equation-audit.md), covering literal
  FIR reactions and RHS trees against P09 with high-precision asymmetric
  probes and exact cancellation of population-weighted transport.
- [Installed legacy-reader evidence](legacy-readers.md) and [positive-time
  result and manifest illustrations](examples/README.md). Offline wire CI
  requires retained original P09 samples. The rehashed corruption witnesses
  preserve transport consistency and fail the independent reference.
- [Strict feasibility, criteria and reproduction](../../conformance/oscillators/p10/README.md).
  The study artifact holds raw trajectories, independent comparisons,
  work counts, methods and settings, source and trace fingerprints, and an
  inventory bound to the reviewed commit. The wire, equation and legacy jobs
  also publish their separate evidence reports.

## Verification

Local environment was macOS arm64 with CPython 3.12.16, uv 0.13.10, Node
24.22.3 and Julia 1.10.13. The archived Julia package used the locked
`conformance/julia_ode` project. The installed Python wheel used the exported
locked runtime only. The hosted [workflow commands](../../.github/workflows/repressilator-candidate.yml)
pin Python 3.12.13, uv 0.11.29 and Julia 1.10.13 on Ubuntu 24.04.

| Status | Local command or group | Result |
|---|---|---|
| PASS | `uv run --project packages/python --locked --offline python scripts/check_repo.py` | Repository harness |
| PASS | `uv run --project packages/python --locked --offline python -m unittest discover -s scripts/tests -v` | Six harness tests |
| PASS | `uv run --project packages/python --locked --offline python -m unittest discover -s spec/oscillators -v` | Focused wire, equation, catalog and illustration tests |
| PASS | Same locked Python unittest command with `-s packages/python/tests`, `tests_native_documents`, `tests_native_fir`, and `tests_native_community` under `packages/python/` | 88, 3, 3 and 16 tests |
| PASS | Isolated wheel interpreter `python -I -m unittest discover -s packages/python/tests -v` and `-s packages/python/tests_native_community` | 88 and 16 tests |
| PASS | `julia --startup-file=no --project="$archive/conformance/julia_ode" packages/julia/test/runtests.jl` and `packages/julia/test_native_community/runtests.jl` with `JULIA_PKG_OFFLINE=true` | 1,549 M0 and 635 P08 assertions |
| PASS | [Installed native reader commands](../../.github/workflows/repressilator-candidate.yml) | 24 typed P10 rejections in each runtime |
| PASS | [Strict study commands](../../conformance/oscillators/p10/README.md#reproduce) | 16 primary, 24 control and 44 component runs. Four strict failure controls |
| PASS | `uv run --project conformance/oscillators --locked --offline python -m unittest discover -s conformance/oscillators -v`, with separate discovery for `references` and `nonlinear` | 14, 9 and 7 tests |
| NOT RUN | P10 native compilation, simulation, capture, reciprocal readback and example installation | PI ratification required |

Independent review should verify exact source and raw byte fingerprints, check
the numerical evidence and discuss the proposed thresholds before PI
ratification. Include the proposed entrywise Jacobian bound in the same PI
decision as the bounded wire and identity contracts, catalog expectations,
and trajectory, cycle and conservation criteria. The candidate artifact
records measured errors and the highest error-to-bound ratio for each
backend and probe. The rejection artifact records observed diagnostics
separately from pending native expectations. Track implementation,
independent native conformance and human acceptance separately on
[#84](https://github.com/DRAGGON-Lab/FENIX/issues/84).
