# ADR proposal — Fixed-volume P10 export to MicroSimulator

**Status: RATIFIED for this fixed-volume CPU export.** On 2026-12-01 the PI
reviewed the proposal in the implementation conversation and replied “yes I
approve it, please implement it.” The decision covers the conversion and
numerical criteria below.

## Scope

Add a FENIX example CLI, `export_repressilator.py DESIGN EXPERIMENT --output RUN_JSON`.
Read both committed documents using the native P10 readers and resolve the
Experiment's exact Design ID, revision and digest before compiling. Accept
`repressilator.single_cell.v1` with six states and its fixed-volume deterministic
ODE semantics. Translate the resolved FIR bindings, including each gate's
sensor, its assigned parameters and the six initial counts. Use the source
molecule names for MicroSimulator species and retain their FIR state IDs as
mapping keys. Preserve the Design and Experiment references, FIR digest,
conversion volume, and state and observable mappings in a versioned optional
Model extension.

The inline `microsimulator.org/v1alpha1` Model uses seconds, one stationary
founder, disabled mechanics, and no growth, division or environmental exchange.
The Run uses CPU, seed `"0"`, a time step of 1/64 s and exactly 2,560,000 steps
for a 40,000 s horizon. The exporter runs in the FENIX environment. MicroSimulator
loads and executes the JSON in its own environment. Record the tested
MicroSimulator revision with the verification evidence because its document
specification is a draft.

Growth, division, spatial signaling, multi-cell models and stochastic execution
are outside this milestone. Retain the existing FENIX BioIR, FIR, mathematical
identity, native solver profiles, and accepted P09 fixtures and P10 tolerances.

## Conversion for ratification

Let `V` be the committed cell volume in litres and `U = 10^15 V` the same
volume in µm³. Choose the radius `r = cbrt(U / (6π))` and the centerline length
`l = 4r`. Serialize engine-representable dimensions and compute the
conversion volume `B = π r²(l + 2r)` in binary64 from those serialized
dimensions. Check that the engine's binary32 bookkeeping volume is also finite
and positive. The target uses the rod's bookkeeping volume for concentration
accounting. At this milestone the dimensions are constant over the run.

For each resolved gate, let `c_m` and `c_p` denote the target concentrations of
its transcript and protein, and let `c_sensor` denote the concentration of
its bound repressor. The proposed mapping is:

| FIR quantity | MicroSimulator quantity |
| --- | --- |
| Initial count `x₀`, molecule/cell | `x₀ / B`, molecule/µm³ |
| Basal and induced rates `b`, `h`, molecule/s per cell | `b / B`, `h / B`, molecule/(µm³·s) |
| Hill threshold `K`, molecule/L | `K*V/B`, molecule/µm³ |
| Translation `β` and decay `γ_m`, `γ_p`, s⁻¹ | Same values and units |
| Hill exponent `n` | Same dimensionless integer |
| Reported concentration `c` | Reconstruct the FENIX count as `B*c` |

With `k = K*V/B` and `G(z) = 1/(1 + z^n)`, the target rates are
`c_m' = b/B + (h/B)*G(c_sensor/k) - γ_m*c_m` and
`c_p' = β*c_m - γ_p*c_p`. This follows from `c = x/B` at fixed `B` and
`(x_sensor/V)/K = c_sensor/k`. Evaluate the Hill factor with the P09
bounded-ratio form on its nonnegative sensor domain. Ensure the native rate
plan keeps both branches finite when it evaluates both operands of a select.

Reject mismatched documents, unsupported templates or profiles, and
conversions whose geometry, initial concentrations or rate constants become
nonfinite or map nonzero values to zero, including during binary32 narrowing.
Check converted thresholds and dimensions for strict positivity. The
verification run requires finite nonnegative counts. A representable document
can still fail that run at a given step size. No general stability claim is
proposed for other Experiments.

## Numerical criteria for ratification

1. **Source and loader checks.** Verify the notebook pair and a second
   Experiment referencing the same Design with changed initial counts and
   kinetic values. Use MicroSimulator's native validator and CPU loader.
   Check all six initial counts and derivatives against independently
   evaluated P09 equations using each Experiment's assigned values and
   resolved state names. Use an asymmetric, nonzero derivative probe so a
   wiring error cannot pass on symmetry. In the CPU check, compare the first
   Euler update directly to `x₀ + Δt*f(x₀)` to avoid cancellation from
   differencing successive states. Proposed rounding bounds are one binary32
   rounding of the expected initial concentration and a first-step absolute
   count error of at most `32u (|x₀| + Δt Σ|rate terms|)`, where
   `u = 2^-24`. Include the original unrounded count in the expected update.
   Exercise exact-source, unsupported-profile and out-of-range rejections.
2. **Analytical conversion control.** Use the existing GFP production–decay
   `baseline-five` case, its independent affine solution and its fixed-step
   Euler recurrence. Run a separate MicroSimulator control built with the
   same conversion at `Δt = 1/64 s` through 100 s. With converted production
   `a` and decay `γ`, compare every CPU concentration against the
   exact-arithmetic recurrence `c_next = (1 - Δt*γ)c + Δt*a`. Start the
   proposed binary32 error budget at `u*|c₀|`. At each step propagate the
   previous budget with `|1 - Δt*γ|` and add
   `8u (|c| + Δt*(|a| + |γ*c|))`, using the observed concentration `c`
   before that step. Report reconstructed counts at 0, 1, 10 and 100 s
   alongside both analytical expectations. The gap between the recurrence
   and the continuous solution measures Euler truncation. The GFP control
   remains outside the exporter's accepted input profile.
3. **Independent six-state trace.** Before comparing, confirm the notebook
   pair has the accepted P09 single-cell equations, volume, parameters and
   initial counts. Verify the accepted archive and the SHA-256 of
   `single-cell-RK4-0.3125.csv.gz` against the P10 positive-time reference
   catalog. Use its FIR-state-to-reference-column mapping with the export
   mapping. Compare the 8,001 samples on `0, 5, …, 40000` s, taken after the
   exact number of CPU updates for each time. After reconstruction, require
   finite nonnegative counts. For each state, report the largest absolute
   count error divided by that state's peak absolute reference count over
   this window, floored at one molecule as in P09. Let `E(Δt)` be the largest
   of those six scores. Require `E(1/16) > E(1/32) > E(1/64)` and
   **`E(1/64) ≤ 0.05`**.
4. **Cycle observations.** Report period and peak-to-trough amplitude
   differences per state on the shared five-second grid. Use midpoint
   upcrossings after the P09 10,000 s transient, interpolate crossing times
   linearly, and average the last six complete cycles of each trace when
   available. Report the available cycle count and any missing metric. These
   are descriptive observations with no additional pass threshold.

Record the native MicroSimulator results and CPU step study separately from
FENIX's native ODE evidence. The feasibility probe against DOP853 informs the
proposed step size. The accepted independent P09 trace governs this comparison.

### References

- [P09 mathematics](../../oscillators/ADR-P09.md) and [nonlinear reference acceptance](../../../docs/verification/p09-nonlinear-reference-acceptance.md)
- [P10 ratification](../../../docs/verification/p10-ratification.md) and [pinned positive-time reference catalog](../../oscillators/examples/positive-time/catalog.json)
- [GFP production–decay example](../../../examples/README.md)
- MicroSimulator checkout documentation in `spec/v1alpha1/model.md`,
  `spec/v1alpha1/run.md`, and `docs/engine/growth.md`
