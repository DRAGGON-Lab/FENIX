# ADR-P05 — Restricted direct stochastic simulation

**Status: PROPOSED.** [Issue #36](https://github.com/DRAGGON-Lab/FENIX/issues/36).
The decision sought covers the mathematical profile, wire semantics, and
[reference and statistical packet](../../../conformance/ssa/README.md).
Production executors and native conformance are subsequent work.

## Model and units

Use a single well-mixed compartment of fixed positive volume in litres. A
state is the integer molecular total in that physical compartment. Each
initial and reached count lies in `0..9007199254740991`. Time is in seconds.
The admitted channels are a source `∅ → X`, a sink `X → ∅`, or a conversion
`X → Y` with distinct states. Reject empty channels, branching, catalysts,
higher-order reactants, Hill/other effective kinetics, explicit time dependence,
transport, growth and spatial, hybrid or tau-leaping execution.

For reactant and product vectors ν and μ the jump is S = μ − ν. A channel
requires every reactant count to meet its multiplicity. Its hazard is
zero otherwise. For a microscopic constant c, the mass-action candidate law
is `a(x) = c ∏ choose(xᵢ, νᵢ)`, in events per second. In this profile the
product is one for a source and x for a sink or conversion. The source c
is events per second, numerically molecules per second for its unit product.
A first-order c is the per-molecule hazard in inverse seconds. Zero c
disables the channel. Negative and nonfinite constants are invalid.

The generator on a test function f is
`L f(x) = Σ aᵣ(x)[f(x + Sᵣ) − f(x)]`. The drift of the count mean is
`S E[a(X)]`, which equals `S a(E[X])` for these affine hazards between
scheduled additions. For any row ℓ with ℓS = 0, ℓx is conserved at each
reaction. Across additions subtract the known cumulative ℓ-weighted
additions to recover the same invariant. Count overflow is an execution
failure even when a channel is chemically available.

Let Ω = Nₐ V, where Nₐ is the exact Avogadro constant in inverse moles,
and z = x/Ω in moles per litre. If an independently defined macroscopic
**reaction-event extent flux** is `k ∏ zᵢ^νᵢ` in mol/(L·s), scaling to
count events multiplies by Ω. Since `choose(x,n)` has leading term xⁿ/n!,
the matching microscopic constant is `c = k ∏ νᵢ! / Ω^(Σνᵢ−1)`. Thus a
macroscopic source requires Ωk and a first-order extent rate uses k.
A distinct bimolecular pair would use k/Ω and identical reactants would
use 2k/Ω with unordered pairs. If the reported k for `2X → …` instead
describes species loss `dz_X/dt = −k z_X²`, the extent coefficient is k/2.
Falling-factorial hazards absorb the factorial into their coefficient.
Finite-count second-order drift involves cross moments or falling-factorial
moments, so deterministic trajectories generally differ from stochastic
means. Higher-order conversion formulas explain these alternatives for
review. The profile accepts explicit microscopic constants in count space,
without automatic conversion or deterministic-law inference.

## Direct method and numeric boundaries

Start at positive zero with the committed initial vector. Validate a nonempty,
finite, nonnegative and strictly increasing binary64 observation grid. The
last time is the horizon. Normalize an input time of negative zero to positive
zero for comparisons and preserve the supplied zero sign in grid transport.
An initial-only grid uses no randomness. Scheduled interventions are atomic
vectors of positive exact count additions at distinct finite, strictly positive
times. Require one vector per time and reject repeated state entries. A
schedule can extend beyond the execution horizon.

At a state, evaluate nonnegative finite binary64 hazards in canonical reaction
ID order, rounding first-order products once under round-to-nearest ties-to-even.
An unavailable channel contributes exact zero. Sum represented hazards exactly
as dyadic rationals to obtain A. If A is positive, round it once to finite
binary64 for `τ = -log(U₁)/round(A)`. Require a finite positive waiting time
and a finite binary64 candidate clock strictly beyond the current clock.
Reject nonfinite or nonadvancing arithmetic even when a boundary could censor
the candidate. Disable reassociation and flush-to-zero. Wait and clock
arithmetic are binary64 under the supported backend's recorded math library.

In real arithmetic the survival probability is exp(−Aτ), and the conditional
probability of channel r is aᵣ/A. Use a second open-interval variate U₂ only
when an event will be applied. Select the first exact dyadic cumulative sum
strictly greater than the exact product `U₂ A`. Equality advances to the
next positive channel. Exact accumulation and threshold comparison avoid
rounded sums losing positive channels or a rounded threshold reaching A.
The finite uniform lattice limits resolution of very small probabilities.

Process observations before the next boundary without resampling the pending
clock. At equality process the state update before observations. An addition
takes precedence over a coincident candidate event, and censors any candidate
after it. Apply the addition atomically, discard the pending candidate and
start a fresh wait from the updated state when another advance is needed.
An event at the horizon applies unless an addition has precedence. An event
after the horizon is censored. With A = 0, hold the state through the next
addition or horizon and draw nothing. Stop once the horizon sample is complete.

Check the per-replicate reaction budget just before a due stochastic update,
before drawing U₂. A zero budget permits an absorbing or censored run. Count
only applied reactions against this budget. Check all components of each
update in exact integer arithmetic before mutating any state. A due event
beyond the budget, invalid arithmetic, RNG exhaustion or out-of-range update
fails explicitly. Prohibit clipping, automatic retry, solver substitution,
and budget escalation. Fail the ensemble on the first failed replicate in
canonical replicate order. Do not emit a successful trajectory record for a
failed ensemble.

## RNG and replay

Use Philox4x32-10 from [Random123](https://random123.com/papers/random123sc11.pdf).
Accept a 128-bit seed encoded as 32 lowercase hex digits. Derive the key from
the first eight bytes of SHA-256 over ASCII `fenix.p05.philox4x32-10.v1`, a zero
byte, the ASCII backend profile ID, a zero byte, and the 16 decoded seed bytes.
Interpret those eight bytes as two little-endian words. Use the counter
`(block_lo, block_hi, replicate_lo, replicate_hi)` with 64-bit block and
replicate indices and zero-based numbering. Consume words in published output
order in pairs, first word high, to obtain unsigned 64-bit r. Map to
`((r >> 12) + 0.5) × 2^-52`. Both endpoints are excluded and the lattice
midpoints are representable. Never reuse a counter or wrap a block index.
Consume each pair in order. After censoring U₁ the next wait uses the next
unconsumed pair, even when it is the second pair of the same block. Each
replicate uses only its own counter range. Backend domains are
`python-direct-ssa/0.1.0` and `julia-direct-ssa/0.1.0`.

Replay is scoped to the same recorded backend, build, math library and
numerical execution configuration. Within one derived key domain, replicate
IDs give disjoint counter inputs. Key derivation maps 128-bit roots and
backend labels to 64-bit keys. Distinct roots or backend labels can yield
the same key, so this policy supplies no unconditional cross-seed key or
stream uniqueness. Independent sampling is the statistical design assumption.
Cross-language gates compare both against independent references.

## Versioned source, FIR and records

Propose an additive BioIR and FIR version `0.4.0` for this closed profile.
Design declares the compartment, states, reactions and microscopic parameter
roles. Experiment binds the exact Design identity, numeric assignments,
initial counts, direct state observables and dated additions. The FIR resolves
those declarations and retains exact source identities and complete role
binding as separate producer provenance. Reuse P01's source envelopes,
case-sensitive ASCII identifiers and JCS content digests, with the new
content version. This closed profile requires only content and digest on
the source envelope. Array order remains significant in source content.
The single-compartment projection uses identical explicit local identifiers
for source and FIR declarations. Verify a one-to-one projection rather
than accepting a caller-supplied name or map as proof of correspondence. Verify all assignments, bindings
and source coverage. Standalone FIR mathematical validation is separate.

The FIR semantic payload contains the schema version, compartment volume,
states and counts, microscopic constants, reactants and products, derived
updates, observables, schedule and capabilities. Canonically sort declarations
by ASCII IDs, state-keyed vectors by state ID, and interventions by exact
represented time. Reject duplicates and validate derived updates before
canonicalization. Use P03's JCS wrapper with domain `fenix.fir` and a new
canonicalization version `0.4.0`. Require integer-form tokens for counts,
multiplicities and signed stoichiometry before binary64 normalization.
Reject signed zero in exact integer fields. Use the existing version-specific
validators for all accepted payloads and digests. P08 and P10 remain SSA-ineligible.

The canonical SSA-only FIR has capabilities `{"ode":false,"ssa":true}`,
an explicit JSON null `deterministic_flux` for every reaction, and an empty
`equations` array. These fields are required and enter canonical identity.
Reject omission, a non-null flux, or a nonempty equation array before
canonicalization. An SSA-only schedule can be empty or contain eligible
additions. Changing the schedule or the mathematical capability changes
identity. The [SSA-only identity catalog](../../../conformance/ssa/ssa-only-identities.json)
pins examples with and without an addition alongside the dual witness.

In the dual-capability variant require `{"ode":true,"ssa":true}`, no interventions and an explicit deterministic flux for
each reaction with the same validated affine count-space drift. For a
source the flux object contains its microscopic parameter ID. For a sink
or conversion the flux object contains that parameter ID and the single
reactant state ID and denotes their product. Match every channel's flux
individually, even when opposing discrepancies cancel in the net drift.
The equation for each state contains its nonzero stoichiometric weights
paired with the matching reaction IDs in canonical reaction order.
When both profiles are available they consume the same verified FIR digest.
Changes to solver, seed, RNG stream, replicate count, grid or budget never
change mathematical identity.

### Mathematical capability and installed support

The dual flag asserts mathematical eligibility only. Every P05 ODE request
fails as unsupported until a reviewed backend explicitly registers support
for P05 FIR 0.4.0. Existing ODE profiles continue to accept their current
versions. Do not down-convert a dual FIR or substitute another FIR to obtain
ODE execution.

The smallest bridge is one separately reviewed native ODE profile over the
same validated dual FIR. Reuse an existing solver and scoped validation
infrastructure. Build the affine RHS from the verified channel fluxes and
equations, use a versioned profile and source-linked ODE result and manifest
that bind the original P05 digest, and test against an independent affine
solution. One bridge on either runtime is enough to demonstrate same-FIR
ODE/SSA execution there. The other runtime would need its own reviewed
profile to claim the same support.

Recommend a separate child issue of EP-06 (#8) for the initial dual-profile
ODE bridge. Its prerequisites are ratified #36 and the P05 FIR validation
and SSA path from #37 or #38 in the chosen runtime. The bridge gates the
dual-execution claim and its same-FIR test. It need not block #37, #38 or
the SSA-only distributional and replay gates in #39 and #40.

Propose distinct `SSAExecutionSpec`, `SSAResult`, and `SSARunManifest`
contracts at version `0.1.0`. Use closed success and failure variants.
Success carries the exact grid, state and observable IDs in canonical order,
zero-based ordered replicate IDs and integer sampled rows with direct
observable copies. The manifest binds exact source identities, FIR digest,
execution profile and settings, output byte SHA-256, per-replicate reaction
counters, RNG algorithm and implementation, seed and stream configuration,
and backend, build and numerical environment. Use exact JSON integer-form
tokens for nonnegative budgets and counters through `2^64−1`; replicate
count is positive through `2^53−1`. Reject booleans and exponent or fraction
tokens in integer fields. Failed manifests carry the failure category and
progress. For a preflight failure, source/FIR or execution fields that cannot be verified are null, the completed replicate
count is zero, and replicate, clock and event count are null. For an execution
failure, the verified source, FIR and settings are required, the failed
replicate is the zero-based completed replicate count, and the last committed
clock and applied event count are required. Failed records carry no result
digest. Failure categories distinguish input/capability, source/identity,
count range, numerical arithmetic, resource exhaustion and RNG exhaustion.
Verified readback checks structural and semantic bindings, coverage and output
fingerprints while preserving supplied record bytes. Ensemble summaries are
derived from the replicate records. Event-history transport is deferred.

The [structural wire draft](../../../conformance/ssa/wire.schema.json) and
[literal positive example](../../../conformance/ssa/wire-record.json)
illustrate the closed fields and version dispatch. Raw numeric token
requirements, dimension and identity checks, exact update and equation
correspondence, and execution-dependent record relationships are semantic
requirements beyond JSON Schema. Normalized identity bytes exclude the
wire envelope, source provenance and all execution records.

## Ratification decision

Request approval of the exact proposed revision and pinned reference
packet, including reaction scope, count basis, intervention priority,
boundary failures, arithmetic and RNG replay policy, identity/transport
rules, and statistical equivalence criterion. Keep #36 open pending that
decision. Native Python and Julia executors, installed conformance and beta
evidence follow under #37–#40. Neither mathematical agreement nor replay
evidence supplies empirical validation.
