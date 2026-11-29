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
| Competing conversion | x=12 and y=z=0, x→y hazard 0.25x and x→z hazard 0.75x events/s | Multinomial over x, y, z with total 12 | 0.5, 2 |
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

For competing conversions with per-molecule hazards a and b, a molecule
survives in X with probability `p_x = exp(−(a+b)t)`. Integrating the
cause-specific densities a exp(−(a+b)s) and b exp(−(a+b)s) gives product
probabilities `p_y = a(1−p_x)/(a+b)` and `p_z = b(1−p_x)/(a+b)`.
Independent molecules give the joint mass
`n!/(x!y!z!) p_x^x p_y^y p_z^z` on x+y+z=n. Each count has a binomial
marginal with mean npᵢ and variance npᵢ(1−pᵢ), and each distinct pair has
covariance −npᵢpⱼ. Conditional on X=x, Y is binomial with n−x trials
and probability a/(a+b). The Decimal oracle uses this factorization.
The BigFloat oracle evaluates the multinomial directly. The
[joint table](competition-reference.json) pins all 91 count triples at
each of the [three registered times](competition.json), including zero.
A wrong 50/50 allocation preserves the survival law while changing
the Y and Z marginals and the joint law.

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
never renormalized. The 91-term competing-conversion table has finite
support and its printed PMF precision fits within the same allowance.

## Prespecified native statistical gate

For each of the six stochastic cases, run 32,768 replicates on the full
registered grid with an explicit 10,000 applied-reaction budget per
replicate. Use a root seed equal to the first 16 bytes of SHA-256 over
ASCII `fenix.p05.conformance.seed.v1`, a zero byte and the ASCII case ID.
Use the separate P05 backend key domains and replicate counters. Record
the resulting roots and full stream settings. Evaluate all configured
replicates including failures, and fail on incomplete coverage, invalid
records, support or conservation violations, or any failed replicate.
Check the absorbing case exactly with zero budget. Report sample means
and sample variances with denominator n−1 alongside the analytical values.

Compute the empirical CDF for x at the original 11 case/time combinations
per backend. For competing conversion, require x+y+z=12 on every row.
At 0.5 and 2 seconds add the x, y and z marginal CDFs and one joint CDF.
The joint CDF uses the ordinal rank of the count triple in ascending
lexicographic (x,y) order on the finite support, with z=12−x−y. This
mapping is injective and fixes the order before simulation. Its distance
is specific to this order. Include all 19 comparisons per backend in the
family, including correlated times and projections. Evaluate the maximum
absolute CDF gap at every integer jump in either distribution, using the union of observed
counts and retained support plus the omitted-tail allowance. Use the
Dvoretzky–Kiefer–Wolfowitz bound with a Bonferroni allocation across
K=38 comparisons and family α=0.01. At n=32,768,
`ε = sqrt(log(2K/α)/(2n)) = 0.01167694596…`.
Require `Dₙ + ε + η <= 0.03` for every comparison. This is an affirmative
equivalence criterion limiting the probability difference at any integer
count threshold to three percentage points. A nonsignificant difference
alone supplies no pass. [Massart's sharp DKW constant](https://doi.org/10.1214/aop/1176990746)

Under the independent-replicate design assumption, the union bound puts
CDF-test false failure below `2.2e-8` when every true CDF equals its reference and
below `0.000675` when all true distances are at most 0.005. For any registered CDF
with true distance at least 0.04, the probability that it passes is below
`9e-14`. These are sampling-design bounds. A fixed-seed CI repeat runs the
same prescribed sample. The audit checks that a 10% birth-rate or death-rate
increase and sampling before the addition at equality each yield CDF
distances above 0.04 at a registered time. It also checks an incorrect
50/50 product split at both competing-conversion times. Retain and
diagnose any failing report. A genuine infrastructure retry uses the identical revision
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
witness verify the literal. The [SSA-only catalog](ssa-only-identities.json)
pins identity bytes and SHA-256 for a source FIR with and without a
scheduled addition. Python and ECMAScript independently reproduce both
identities. The wire audit rejects omitted or non-null deterministic fields,
populated equations on SSA-only FIR, an unsupported dual claim on an
SSA-only model, and dual FIR with a schedule, null flux or empty equations.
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
