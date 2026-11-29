# Proposed P05 independent reference and verification packet

These references support [ADR-P05](../../spec/execution/proposals/ADR-P05.md)
for [#36](https://github.com/DRAGGON-Lab/FENIX/issues/36). The catalog and
thresholds are candidates for PI review. The evaluators import no FENIX
code. Native execution and statistical conformance are **NOT RUN**.

## Analytical reference cases

All rates and times below are exactly representable binary64 values.
States are integer molecular totals in a single one-litre compartment
and time is in seconds. Values are mathematical test inputs.

| Case | Initial condition and propensity | Observed count law | Primary observation times |
| --- | --- | --- | --- |
| Constant birth | x=2, source rate 2 events/s | 2 + Pois(2t) | 0.5, 2 |
| Pure death | x=8, sink hazard 0.5x events/s | Bin(8, exp(−0.5t)) | 1, 3 |
| Immigration–death | x=4, source rate 2 events/s and sink hazard 0.5x events/s | Bin(4, p) + Pois(4(1−p)), p=exp(−0.5t) | 1, 3 |
| Conversion | x=12 and y=3, x→y hazard 0.75x events/s | x is Bin(12, exp(−0.75t)), y=15−x pathwise | 0.5, 2 |
| Scheduled addition | x=4, sink hazard 0.5x events/s, add 3 at t=1 | Bin(4, exp(−0.5t)) plus Bin(3, exp(−0.5(t−1))) from t=1 onward | 0.5, 1, 2 |
| Absorption | x=0, sink hazard 0.5x events/s | point mass at zero, zero events | Exact grid 0, 1, 3 |

The source count follows a Poisson process. A constant per-molecule sink or
conversion gives independent exponential lifetimes, so survivor counts are
binomial. Thinning source arrivals by their time-dependent probability of
surviving until t gives a Poisson count with mean
`∫₀ᵗ α exp(−β(t−s)) ds = (α/β)(1−exp(−βt))`. Independent cohorts add by
convolution. This gives the immigration–death case mean 4 at every t while
its variance and distribution change. The scheduled cohort has survival
probability one at its addition time. For each cohort Bin(n,p), mean and
variance are np and np(1−p). For Pois(λ), both are λ. Independent sums add
their means and variances.

Support is bounded by the cohort totals in death, conversion and addition.
Birth stays at or above 2 and immigration–death stays nonnegative.
The theoretical Poisson laws have infinite support. A finite count
or budget failure in an execution invalidates the statistical receipt.
These marginals test distributions on the registered grid. They leave
general paths, long-time behavior and empirical validity outside the claim.

The [case definitions](cases.json) include time zero for exact checks.
The [pinned rows](marginals.json) contain means, variances and unnormalized
probability masses. The Decimal evaluator uses a Poisson recurrence.
The independent BigFloat evaluator uses direct factorial PMFs and a
separately written convolution. Verify both at two precisions. The Poisson
cutoff is 64 arrivals, with omitted mass bounded by
`p₆₅/(1−λ/66)`. The largest registered λ is 4. The cutoff bound and at
most 77 independently rounded PMF entries with 45 decimal places fit
within an absolute CDF allowance η = `1e-25`. The two high-precision
evaluations also check mass and tail consistency. The omitted tail is
never renormalized.

## Prespecified native statistical gate

For each of the five stochastic cases, run 32,768 replicates on the full
registered grid with an explicit 10,000 applied-reaction budget per
replicate. Use a root seed equal to the first 16 bytes of SHA-256 over
ASCII `fenix.p05.conformance.seed.v1`, a zero byte and the ASCII case ID.
Use the separate P05 backend key domains and replicate counters. Record
the resulting roots and full stream settings. Evaluate all configured
replicates including failures, and fail on incomplete coverage, invalid
records, support or conservation violations, or any failed replicate.
Check the absorbing case exactly with zero budget. Report sample means
and sample variances with denominator n−1 alongside the analytical values.

Compute the empirical CDF separately for the count x at the 11 primary
case/time combinations per backend. Count each combination once in the
family, including correlated times. Evaluate the maximum absolute CDF gap
at every integer jump in either distribution, using the union of observed
counts and retained support plus the omitted-tail allowance. Use the
Dvoretzky–Kiefer–Wolfowitz bound with a Bonferroni allocation across
K=22 comparisons and family α=0.01. At n=32,768,
`ε = sqrt(log(2K/α)/(2n)) = 0.0113142149…`.
Require `Dₙ + ε + η <= 0.03` for every comparison. This is an affirmative
equivalence criterion limiting the probability difference at any integer
count threshold to three percentage points. A nonsignificant difference
alone supplies no pass. [Massart's sharp DKW constant](https://doi.org/10.1214/aop/1176990746)

Under the independent-replicate design assumption, the union bound puts
CDF-test false failure below `6e-9` when every true CDF equals its reference and
below `0.000206` when all true distances are at most 0.005. For any marginal
with true distance at least 0.04, the probability that it passes is below
`3e-13`. These are sampling-design bounds. A fixed-seed CI repeat runs the
same prescribed sample. The audit checks that a 10% birth-rate or death-rate
increase and sampling before the addition at equality each yield CDF
distances above 0.04 at a registered time. Retain any failing report and
diagnose it. A genuine infrastructure retry uses the identical revision
and settings, with its reason recorded. No seed shopping, sample
replacement or post-hoc margin changes.

## Boundary and transport witnesses

The [catalog](controls.json) records exact-selection controls, scripted
clock boundaries and proposed rejection routes. The arithmetic audit
exercises a single boundary without a trajectory loop. The abstract
selector witness at 0.5 uses a valid mathematical uniform outside the
generated odd-midpoint lattice. The separate reachable equality witness
uses the smallest generated uniform. Native parser, producer, executor
and readback rejections remain **NOT RUN**. A conversion must conserve
the total even when an overflowing destination makes a due update fail
atomically.

The [RNG vectors](rng-vectors.json) retain published known answers and
profile-specific keys, counters, words and uniforms. The words were
computed with the upstream header. The local audit rederives them with
independent integer arithmetic and checks both open-interval endpoints.
[Random123 vectors at the pinned revision](https://github.com/DEShawResearch/random123/blob/9545ff6413f258be2f04c1d319d99aaef7521150/tests/kat_vectors)

The [wire proposal](wire.schema.json) and [example](wire-record.json) include
a committed Design and Experiment, a dual FIR, a successful zero-only result
and a preflight failure. The example links the
[exact result bytes](wire-result.json) and [exact FIR identity bytes](wire-example.jcs)
with SHA-256. Python's RFC 8785 implementation and a separate ECMAScript
witness verify the literal. The structural audit exercises seven mutations.
Semantic and raw-token rejection routes remain future native gates.

## Reproduce

Use Python 3.12, uv 0.11.29, Node 24 and Julia 1.10.13 with the existing
locked environments. Check fingerprints from the repository root.

```sh
shasum -a 256 -c conformance/ssa/SHA256SUMS
python3.12 conformance/ssa/reference.py
python3.12 conformance/ssa/audit.py
uv sync --project packages/python --locked
uv run --project packages/python --locked --offline python conformance/ssa/audit_wire.py
node conformance/ssa/check_identity.cjs
julia --project=conformance/julia -e 'using Pkg; Pkg.instantiate()'
JULIA_PKG_OFFLINE=true julia --project=conformance/julia conformance/ssa/reference.jl
```

The review revision and checksummed files identify the proposed bundle.
The candidate writer uses an explicitly supplied new path and refuses
to overwrite. The normal verifiers only read expectations. Any change
following acceptance requires the applicable scientific review and
approval. Repository files remain available after hosted jobs expire.
