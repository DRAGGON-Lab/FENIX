# Proposed P05 Python ODE profile and records

**Status** PROPOSED. Implementation requires explicit PI ratification of this
profile and its numerical and wire rules.

[Issue #112](https://github.com/DRAGGON-Lab/FENIX/issues/112) proposes a Python
SciPy bridge for the existing P05 mathematical dual-capability FIR 0.4.0.
[ADR-P05](ADR-P05.md) defines that FIR, its source relationships and identity.
[ADR-P04](ADR-P04.md) supplies the existing DOP853 execution policy.
[ADR-P07](../../results/proposals/ADR-P07.md) supplies the precedent for
successful source-linked records. This profile has its own version and record
kinds. Legacy ODE dispatch continues to enforce its existing admissibility
rules.

## Eligibility and affine execution

The installed profile ID is `python-scipy-dop853-p05/0.1.0`. Its only input
model is a validated, source-linked P05 FIR 0.4.0 with both capability flags set
to true and an empty intervention schedule. The caller supplies the verified
Design, Experiment and original FIR. Before execution or readback, validate the
source bindings and require exact equality of the original FIR's provenance,
canonical identity bytes and digest to a fresh compile from those documents.
The solver consumes the supplied FIR. The original source and FIR identities
are used in the result and manifest.

Resolve the parameter and optional reactant IDs for every validated
`deterministic_flux` against that FIR. A constant flux is the parameter value.
A first-order flux is the parameter value multiplied by its current reactant
count. Evaluate each flux once per RHS call, then accumulate its signed
contribution to each state by traversing the validated equation terms in FIR
order. Use binary64 multiplication and addition with separate operations and
ordinary underflow. Nonfinite fluxes, derivatives or backend samples fail.
The initial state is the FIR's exact integer counts represented in binary64.
All state and observable values are total molecular counts in the one fixed
compartment. Named observables read their mapped state values directly.

Expose separate P05 entry points for run and readback and a frozen
`P05ODEExecutionSpec`. Require explicit observation times, relative and
absolute tolerances, maximum step in seconds and RHS-evaluation budget. Use
the P04 finite, nonnegative, strictly increasing binary64 grid rules and
positive finite tolerance and step rules. Require `rtol >= 100 * 2^-52`.
The budget is an exact integer from 1 through `2^53 - 1`. Absolute tolerance
is in molecules and relative tolerance is dimensionless.

Call the pinned SciPy dependency through `solve_ivp` with
`method="DOP853"`, `t_span=(0, last_requested_time)`,
`t_eval=observation_times`, explicit `rtol`, `atol` and `max_step`,
`first_step=None`, `vectorized=False`, `dense_output=False` and no events.
Count each actual RHS invocation and fail before an evaluation beyond budget.
A zero-only grid returns the initial state with zero evaluations after full
eligibility and settings checks. For a nonzero horizon require successful
termination, the complete numerically aligned requested grid, and a finite
binary64 row of the expected width for every requested time. Preserve the
requested grid's exact binary64 words in the record. Reject negative sampled
counts, including negative subnormals. Permit signed zero with no clipping.

Validation rejects unrecognized profiles, SSA-only models, interventions,
stale or missing source bindings, and FIR identity mismatches before invoking
SciPy. Validation diagnostics use the P05 `input`, `capability` and
`source-identity` categories. Execution diagnostics carry the P05 ODE
settings and actual RHS evaluation count with the existing Python P04
categories `WORK_LIMIT`, `NONFINITE`, `SOLVER_FAILURE`, `INVALID_OUTPUT` and
`NEGATIVE_STATE`. A failure raises a typed exception and yields neither a
success record nor partial result bytes. Restrict the execution API to the
declared settings and built-in solver.

## Version 0.1.0 wire contract

The records use strict UTF-8 JSON, closed field sets, and unique member names.
Numeric settings, times and result values use finite binary64 JSON numbers.
Budgets, source revisions and counters use exact integer-form tokens. The
reader checks the original result SHA-256 and returns the original supplied
result and manifest bytes. Formatting can vary across valid byte sequences.

| Record | Required fields and values |
| --- | --- |
| Execution | `kind: P05ODEExecutionSpec`, `schema_version: 0.1.0`, `profile`, `observation_times`, `rtol`, `atol`, `max_step`, `max_nfev` |
| Result | `kind: P05ODEResult`, `schema_version: 0.1.0`, `fir_digest`, `time_unit: s`, `count_unit: molecule`, `observation_times`, `state_ids`, `observable_ids`, `counts`, `observables` |
| Successful manifest | `kind: P05ODERunManifest`, `schema_version: 0.1.0`, `status: success`, `sources`, `fir`, `execution`, `backend`, `rhs_evaluations`, `result_sha256` |

The manifest's `sources` contains exactly `design` and `experiment`, each a
P05 source reference with `schema_version`, `id`, `revision` and `digest`.
Its `fir` contains `schema_version: 0.4.0`,
`canonicalization_version: 0.4.0` and the original `digest`.
Its `execution` contains the complete execution record. Its `backend`
contains `method: DOP853`, `first_step: null`, `vectorized: false`,
`dense_output: false`, `events: false`, and nonempty
`fenix_version`, `scipy_version`, `numpy_version`, `python_version` and
`numerical_environment` strings. The manifest specifies the execution and its
producing environment. Readback validates the declared metadata structure and
fixed options.

Counts and observables are arrays of rows, one per requested time. Columns
follow the original FIR's canonical state and observable order. Direct
observable values must have the same binary64 words as their source values.
A zero time requires the exact initial counts numerically. Result and
execution grids must match the caller's execution settings by binary64
words. The `rhs_evaluations` counter is zero at a zero-only horizon and
between 1 and the budget for a positive horizon. The reader requires locally
verified sources, the original FIR and the expected execution settings.
It rechecks their bindings before validating result payload and hashes.

## Acceptance evidence

- Use the original committed dual P05 Design, Experiment and FIR in the
  [wire witness](../../../conformance/ssa/wire-record.json). Check the pinned
  FIR bytes and digest before and after both native calls, show identical
  source links in both manifests, and verify original Python ODE artifact
  bytes through the proposed reader.
- Compute independent closed-form affine solutions for immigration–death
  and at least one coupled conversion with separately named state and direct
  observable columns. Cover zero rates, a zero-only grid and a late-start
  grid. Use absolute error `<= 1e-9 + 1e-8 * abs(reference)` at each
  registered sample. The Python producer and oracle are separate.
- At the same checked grid, report the SSA ensemble mean, unbiased sample
  variance and Monte Carlo standard error of the mean. Keep these
  descriptive uncertainty results separate from the deterministic
  sampled-error criterion.
- Reject the accepted SSA-only witnesses with and without an addition,
  stale source or digest, unsupported profile, legacy ODE dispatch,
  incomplete solver output, exhausted RHS budget and corrupted readback.
  Retain the installed SSA and M0, M1 and P10 regressions.

PI approval is requested for the profile ID and dispatch, evaluation order,
numerical settings and sampled-error criterion, closed portable wire records,
and failure behavior above. Separate engineering and scientific reviews of
the implementation, manual merge and landed verification precede any claim
of installed dual execution.
