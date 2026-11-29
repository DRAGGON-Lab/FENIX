# Native P10 integration and acceptance packet

The proposed acceptance covers two deterministic oscillator templates. The
single-cell template has six mRNA and protein states in a repressing ring.
The distributed template has 18 states across three fixed-population strains
and the shared medium. Intracellular counts are per representative cell, and
medium counts are totals. The tested methods are Python/SciPy DOP853 and Radau
and Julia/SciML Tsit5 and Rodas5P. Julia exposes an exact configurable iteration
budget with a default of `1_000_000`, independent of the RHS evaluation budget.
The scientific criteria and reference fingerprints are recorded in the
[P10 ratification and iteration-budget amendment](p10-ratification.md).

## Revision and verification status

| Evidence | Revision | Status |
| --- | --- | --- |
| Native language delivery | Main `844227fc6313d2db72de8dcbbc6ee0bb37b5d983`, Git tree `e7aa7e1fa869d4fca15092866669a1bb9696505e` | **PASS** · 36 hosted jobs across 13 workflows |
| Historical local installed gate | `ce379a9e88522dced2124939ce072893de5d23da`, Git tree `395fa7a9d3d3457894bcff83205073208ab75ce3` | **PASS** · 84 numerical cases, 84 reciprocal byte-preserving readbacks, 81 catalog routes, four native Jacobian comparisons, four non-default budget captures and ten full-horizon demonstrations |
| Hosted gate on the reviewed integration head | Record the exact revision and tree in the PR evidence | **NOT RUN** at packet preparation |
| Hosted gate on the integration merge | Record the exact main revision and tree in the acceptance request | **NOT RUN** at packet preparation |

Native delivery and its regression status are recorded on the
[verified main commit](https://github.com/DRAGGON-Lab/FENIX/commit/844227fc6313d2db72de8dcbbc6ee0bb37b5d983/checks).
The historical local run matched all 84 default result and FIR identity
fingerprints from its preceding local baseline. Independently comparing the
rehashed corruption witness detected its altered value after source-linked
readback accepted the supplied record. Future hosted results have their own
commit, tree and artifact inventory.

## Historical local numerical evidence

| Quantity | Worst observed | Accepted bound |
| --- | ---: | ---: |
| Peak-scaled trajectory error | `3.3575e-7` | `1e-5` |
| Fractional period discrepancy | `8.6539e-10` | `0.005` |
| Fractional amplitude discrepancy | `3.8237e-9` | `0.01` |
| Phase discrepancy in cycles | `1.9232e-10` | `0.01` |
| Population-weighted inventory error as a fraction of the envelope | `0.765702` | `1` |
| Analytical state error as a fraction of its bound | `3.4471e-5` | `1` |
| Analytical conservation error as a fraction of its bound | `2.828e-07` | `1` |
| Entrywise Jacobian error as a fraction of its bound | `1.9655e-4` | `1` |

The 84 cases comprise 16 primary, 24 control and 44 analytical runs. The primary
runs met the sustained-cycle and stability criteria, and the controls remained
non-sustained. The analytical runs passed the accepted conservation checks. Both
native callbacks passed at both asymmetric probes under the entrywise bound
`abs(J_native - J_ref) <= 1e-14 + 1e-12 * abs(J_ref)`.

The numerical report SHA-256 is
`afad6cf9ebe806491a9eba0f2e5827464030b5b3da517925f00b05ea8efa615b`.
The inventory SHA-256 is
`0c1970b1a81bc904a2b147c0c4242fca6930b2ed809c303a8b6397ee18cdcced`.
The [installed gate instructions](../../conformance/native_oscillators/README.md)
describe the runtime-only Python wheel, the Julia source archive and separate
depot, and the pinned P09 inputs. The hosted gate publishes reports, source
and evidence fingerprints, exact run bytes, CSVs and full-horizon plots.

## Representative demonstrations

These figures are from the historical `ce379a9` evidence. The repository
copies trim line-end whitespace in the SVG markup. The
[Python commands](../../packages/python/README.md#native-p10-oscillators)
and [Julia commands](../../packages/julia/README.md#runnable-examples) author
a Design and Experiment, compile the FIR, solve and verify readback. Their
full 80,000-second grids contain 16,001 samples at five-second intervals.
Both languages provide the low-gain controls and the three-strain
broken-communication control.

![Single-cell circuit with three repressing gates](p10-figures/single-cell-network.svg)

The three proteins repress the next gate in the single-cell ring. The
diagram depicts the template used by the Python/DOP853 demonstration.
Python single-cell FIR digest
`eb856e7b533c03b28fe422c3929a9c3ba5c67a6ed7b12472bad0b41fc4a3981e`.

![Single-cell mRNA and protein expression detail](p10-figures/single-cell-expression-detail.svg)

Python/DOP853 expression over the final 6,000 seconds. Result SHA-256
`1449a99e870b4e6744e6a7c4d631e95ae9581a7a888cd4fdfd8919dcd4090c13`.

![Three-strain circuit exchanging signals with a shared medium](p10-figures/three-strain-network.svg)

Each strain expresses one gate. Its output signal passes through the
shared medium and represses the next gate. Signal exchange is
bidirectional between each strain and the medium. The diagram depicts
the template used by the Julia/Rodas5P demonstration. Julia three-strain
FIR digest `ba6da54eb176c340f6d4c73cc872f6b0eb30798c9cecc58e5098a745a21278e3`.

![Three-strain intracellular and extracellular signaling detail](p10-figures/three-strain-signals-detail.svg)

Julia/Rodas5P signal counts over the final 6,000 seconds. Result SHA-256
`98bf4e9f29357beaf88783f77b6a5179f3c8cb1829e7fe05c387e98fe3a81d5c`.

## Boundaries and decision

The evidence tests the mathematical models and their numerical execution
against independent analytical and numerical references. Empirical biological
validation requires separate experimental evidence. The bounded capability
covers the two closed fixed-volume templates, with fixed populations and
no growth, spatial dynamics or stochastic execution. Extreme-scale checks
are tracked in [#100](https://github.com/DRAGGON-Lab/FENIX/issues/100).

The PI decision applies to the verified integration main revision after
manual merge and the complete post-merge gate. Record the exact revision,
tree, hosted artifact fingerprints and explicit PI approval before closing
[#84](https://github.com/DRAGGON-Lab/FENIX/issues/84).
