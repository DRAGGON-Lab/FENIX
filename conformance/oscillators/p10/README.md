# Proposed P10 strict method evidence

The study uses the pinned P09 primary cases, the two Hill-one controls and
the broken-communication control. It runs DOP853, Radau, Tsit5 and Rodas5P
at the original baseline and refined settings. All runs request the full
80,000-second horizon, a five-second grid and the original RHS budget.
SciML also records its one-million iteration limit. The same four methods
run the 11 accepted analytical cases at the existing component comparison
settings. Neither driver imports native FENIX.

The drivers check the first nonfinite or negative nonlinear sensing stage,
RHS work exhaustion, invalid returned counts and incomplete requested grids.
Successful raw trajectories and work counts are retained separately from
the manifest illustrations. Tests force the stage, negative returned count
and missing-grid conditions at known coordinates and exercise the RHS
budget with the configured solver.

## Proposed numerical criteria

- Compare each full trajectory to the finest accepted P09 RK4 trace by
  explicit FIR role mapping. The limit for a state is `1e-5 * max(1, peak)`,
  where peak is the maximum absolute reference count over the whole grid.
- In 10,000–40,000 s and 50,000–80,000 s, interpolate midpoint upcrossings
  using each protein's window-level midpoint. For the last six completed
  cycles, compare mean crossing interval, peak-to-trough amplitude and
  circular phase measured relative to `p1`. Use the existing P09
  investigation limits of 0.5% period, 1% amplitude and 0.01 cycles phase.
  Apply the existing P09 stability, prominence, separation and between-window
  drift limits. The three negative controls must remain non-sustained.
- Compare each weighted signal inventory change to the cumulative trapezoid
  integral of synthesis minus intracellular and medium losses from the pinned
  RK4 trace. The allowed envelope at time (t) is the absolute reference
  quadrature residual at (t) plus twice the sum of the per-state trajectory
  bounds weighted by the populations and the medium weight of one. The factor
  of two covers both inventory endpoints. The report retains the reference
  residual separately. The heterogeneous closed-transport component checks
  the conserved analytical inventory with the weighted analytical sample
  bounds.
- At the two asymmetric P10 probes, compare each backend Jacobian to centered
  differences of the independently authored P09 count-space laws at high
  precision and two perturbation scales. Align both axes by FIR state ID and
  keep the Decimal reference through comparison. The proposed inclusive bound
  is `|J_native − J_ref| ≤ 1e-14 s⁻¹ + 1e-12 × |J_ref|` per entry. The absolute
  term covers zero and near-zero entries and the relative term scales with
  larger derivatives. The report includes each backend and probe's worst entry,
  error-to-bound ratio, step-refinement and precision gaps. After PI approval
  and merge, both native backends must pass the same independent comparator in
  conformance CI.

## Reproduce

Use Python 3.12, the locked oscillator environment, Julia 1.10.13 and the
locked `conformance/julia_ode` project. The shared download command fetches
the P09 archive from the versioned release and verifies it against the
accepted catalog. The retained-sample check verifies the full archive and both trace hashes,
compares the original header and all four retained rows byte for byte, and
then verifies each projected value. Its receipt is included in the strict
inventory with archive, trace and retained-sample fingerprints. Wire CI uses
the retained rows offline.

```sh
python3 scripts/download_p09_reference.py /tmp/p09-study.zip
uv sync --project conformance/oscillators --locked
uv sync --project packages/python --locked
julia --project=conformance/julia_ode -e 'using Pkg; Pkg.instantiate()'
uv run --project conformance/oscillators --locked --offline python -m unittest discover -s conformance/oscillators/p10 -v
uv run --project conformance/oscillators --locked --offline python conformance/oscillators/p10/strict.py artifacts/p10-strict
JULIA_PKG_OFFLINE=true julia --project=conformance/julia_ode conformance/oscillators/p10/strict.jl artifacts/p10-strict/inputs.json artifacts/p10-strict spec/oscillators/equation-probes.json
uv run --project packages/python --locked --offline python spec/oscillators/check_reference_results.py --archive /tmp/p09-study.zip --report artifacts/p10-strict/p09-archive.json
uv run --project conformance/oscillators --locked --offline python conformance/oscillators/p10/test_strict.py --report artifacts/p10-strict/study-observations.json
uv run --project conformance/oscillators --locked --offline python conformance/oscillators/p10/compare.py artifacts/p10-strict /tmp/p09-study.zip
python conformance/oscillators/p10/inventory.py artifacts/p10-strict
```

Local matrix **PASS** on macOS arm64 with CPython 3.12.16, uv 0.13.10, SciPy
1.18.1, NumPy 2.5.5 and Julia 1.10.13 with SciMLBase 3.58.0,
OrdinaryDiffEqTsit5 2.1.5 and OrdinaryDiffEqRosenbrock 2.7.5. The comparison
passed all 16 primary, 24 control and 44 component runs. Maximum peak-scaled
trajectory error was about 3.36e-7. The asymmetric Jacobians differed from the
independent estimates by at most 8.89e-16 in absolute value. These runs are
study evidence. The supported profiles and final tolerances remain proposed.
