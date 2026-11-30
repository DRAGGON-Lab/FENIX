# P05 beta evidence

## Combined-main verification

The installed P05 statistical gate and the Python DOP853 bridge passed on
combined main at `6246a9765ecc05b16c75ccf217a386bf2087156f`, tree
`c0814305af87fe6ecef151cd10faa22177b58204`. All 17 push workflows and 40
jobs passed on that revision. This is combined-main evidence for [#39
closure](https://github.com/DRAGGON-Lab/FENIX/issues/39#issuecomment-7287991591)
and [#112 closure](https://github.com/DRAGGON-Lab/FENIX/issues/112#issuecomment-7287993013).
The issue receipts distinguish PI-attested independent reviews, the #39
independent artifact replay, and the newer combined-main author checks.

| Combined-main gate | Observed result | Original archive |
| --- | --- | --- |
| Installed SSA | 38 of 38 comparisons passed, 393,216 stochastic replicates and exact absorption | [Run 46480364480](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46480364480/artifacts/15407801929) |
| Installed Python ODE | Seven cases, 17 times and 60 values passed, with a maximum error-to-bound ratio of 0.006796556744263884 | [Run 46480365428](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46480365428/artifacts/15407875266) |

The SSA maximum bounds were 0.0174042875236735214 for Python and
0.0182787059620388782 for Julia, against 0.03. Both maxima occurred for
scheduled addition at 0.5 s. The SSA archive hash was
`860e09df95ce81b0ce39453f69dbc13a546379c172906b207e89d6d27b2db80d`;
the hash of its 260-entry inventory was
`9790f094c14655eb2d63e45eb581e2101c28d9d0efde060c3705f2f5bfe2420b`.
The 46-file ODE archive hash was
`f6b154b737bfd64c7d558c0791dd1efd080f36b3ac6bb67f28b4dc69eda810f0`.

## Final-main verification

PR #115 landed at `e992c36395f58ce8fa7d0a21c74c99fa912e9673`, tree
`b275e7b05db1e11ea1a8e0131b744c43e4141290`. The landed tree matches the
reviewed tree. The PI attested that the engineering and scientific reviews
passed on head `23f130bfd3a43aba84cd520744d61be9a2559863` and approved
the #40 work. [PI review receipt](https://github.com/DRAGGON-Lab/FENIX/pull/115#issuecomment-7291268507)

All 17 push workflows and 40 jobs passed on the landed commit, including the
M0, M1 and P10 regressions. The installed beta run regenerated nine SVGs and
23 plot-data CSVs. All 32 figure and data hashes matched the reviewed Linux
run. Author verification checked the archive and its 682-file inventory,
recomputed the SSA statistics and coverage byte for byte, and verified the
Python wheel, Julia source archive, locks and ODE readback.
[Landed beta run](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46508560250) ·
[CI receipts](https://github.com/DRAGGON-Lab/FENIX/releases/download/m2-p05-evidence-e992c36/final-main-ci.json) ·
[Author audit](https://github.com/DRAGGON-Lab/FENIX/releases/download/m2-p05-evidence-e992c36/final-main-beta-audit.json)

| Final-main gate | Result |
| --- | --- |
| Installed SSA | All 38 comparisons passed over 393,216 stochastic replicates, plus exact zero-budget absorption. Maximum bounds were 0.017404287523673521 for Python and 0.018278705962038878 for Julia, against 0.03. |
| Installed Python DOP853 | All 60 count and observable comparisons passed across seven cases and 17 sampled times. The largest error-to-bound ratio was 0.0067965567442638835. |
| Same-FIR demonstrations | Birth, immigration–death and competing conversion bound both Python profiles to the same FIR and source references in each case. |
| Serial replay and reciprocal readback | All 16 case/backend replay checks and 16 reciprocal receipts passed. Parallel replay was **NOT RUN** because the profiles expose serial execution. |
| Competing-conversion allocation control | X survival and total counts were preserved. Both readers verified transport. Product and lexicographic joint comparisons failed as expected. |

The [38 SSA comparisons](https://github.com/DRAGGON-Lab/FENIX/releases/download/m2-p05-evidence-e992c36/final-main-statistics.json)
and [60 ODE comparisons](https://github.com/DRAGGON-Lab/FENIX/releases/download/m2-p05-evidence-e992c36/final-main-ode-comparisons.json)
retain observed values and bounds. The evidence-only release includes the
original combined-main archives and the final-main bundle, with a published
SHA-256 manifest. The final-main archive SHA-256 is
`86472abe56ea528995902c932d25bb96ebfe9581df0fc8d90ce5f2eb04768ec4`.
The inventory SHA-256 is
`74bd0b314f79b69df8e9b02fbb8d18420a83b5f729c3687e5bd1983f725d450d`.
[Evidence release](https://github.com/DRAGGON-Lab/FENIX/releases/tag/m2-p05-evidence-e992c36)

## EP-06 PI acceptance

The PI accepted the bounded M2 scientific milestone at
commit `e992c36395f58ce8fa7d0a21c74c99fa912e9673`, tree
`b275e7b05db1e11ea1a8e0131b744c43e4141290`. The scope covers the ratified
single-compartment, count-space, serial direct SSA profiles in Python and
Julia and the installed Python DOP853 bridge for eligible unscheduled dual
P05 FIR 0.4.0. Julia P05 ODE, mathematical extensions and #100 remain outside
the decision. The full packet identifies both installed environments, the
exact mathematical and execution bindings, figures and data, replay
guarantees, and review records.
[Full decision packet](https://github.com/DRAGGON-Lab/FENIX/releases/download/m2-p05-evidence-e992c36/ep06-decision-packet.md)

The tracker records all six child issues as completed, including
[#40](https://github.com/DRAGGON-Lab/FENIX/issues/40#issuecomment-7291824727).
The PI attested that they completed the engineering and scientific reviews of
documentation head `4b635901a06152a1510c6bfdd5061edfb8fbef9f` and stated:

> I did the engineering and scientific review and approve this work

The decision applies to the landed evidence revision and tree above. The
tracker closure follows the merge of this acceptance record.
[PI approval receipt](https://github.com/DRAGGON-Lab/FENIX/pull/116#issuecomment-7293174680) ·
[EP-06 decision request](https://github.com/DRAGGON-Lab/FENIX/issues/8#issuecomment-7291827247)

## Installed capability matrix

| FIR family | Python | Julia |
| --- | --- | --- |
| M0 production–degradation ODE | SciPy DOP853 and Radau | SciML Tsit5 and Rodas5P |
| M1 P08 fixed-population sender–receiver ODE | Bounded native profile | Bounded native profile |
| P10 bounded single-cell and three-strain oscillator ODE | Bounded native profile | Bounded native profile |
| P05 0.4.0 SSA-only, with supported count additions | `python-direct-ssa/0.1.0` | `julia-direct-ssa/0.1.0` |
| P05 0.4.0 eligible unscheduled dual, SSA | `python-direct-ssa/0.1.0` | `julia-direct-ssa/0.1.0` |
| P05 0.4.0 eligible unscheduled dual, ODE | `python-scipy-dop853-p05/0.1.0` | Unsupported |

P05 is limited to the ratified count-space, single-compartment birth, first-order
death and conversion channels and supported scheduled additions. Higher-order,
multicompartment, growth and non-addition intervention mathematics remain
outside the bounded profile. The [P05 ADR](../../../spec/execution/proposals/ADR-P05.md)
and the [Python ODE ratification](../p05-python-ode-ratification.md) define the
eligibility and rejection rules.

## Run the installed bundle

Use a clean checkout with Python 3.12, uv 0.11.29 and Julia 1.10.13. From the
repository root, choose a new output directory.

```sh
mkdir -p artifacts
bash conformance/native_ssa/run.sh --beta artifacts/p05-beta
python3.12 conformance/p05_beta/bundle.py inventory artifacts/p05-beta
```

The runner checks both pinned manifests before dependency preparation. It
exports the exact Julia source archive, builds and installs a Python wheel
with hash-locked runtime requirements, and prepares the existing locked
Matplotlib project. Linux uses `sudo unshare` and macOS uses `sandbox-exec`
for the offline stage. Conformance, the ODE packet, examples, replay, and
readback use that same installed wheel and Julia archive/depot. Plotting has
its own locked Python environment. Running the script without `--beta`
executes the standalone #39 matrix.

The bundle includes the wheel, runtime requirements, Julia source archive
and project and manifest locks, figure environment lock and fingerprints,
reproduction tools, raw inputs and records, reference files, statistical
comparisons, deterministic checks, mutation receipts and results, stage
status and a commit- and tree-bound size and SHA-256 inventory. The runner
inventories partial evidence if a stage fails.

## Examples and plots

The package examples run birth, death, immigration–death, conversion, scheduled
addition, absorption and competing conversion. Their settings use the registered
observation grid and seed derivation. Each stochastic example defaults to 32
replicates. Absorption uses replicate ID 0 and a zero reaction budget. The other
trajectories show replicate IDs 0–3, selected before execution. Lines connect
observations on the recorded grid. Molecular counts between samples are unknown
from these records. Distribution plots and statistics use the full #39
ensembles. Each case exports trajectories, analytical and empirical means and
variances, mean ± one Monte Carlo standard error, and PMFs and CDFs on the
accepted support. The panels show PMFs and CDFs at the final recorded time and
the CSVs include every recorded time. Empirical variance and standard error
fields are blank for singleton absorption.

The [Python dual example](../../../packages/python/examples/p05/dual_example.py)
runs the pinned positive-horizon birth witness and the eligible
immigration–death and competing-conversion models from the accepted ODE packet.
Each example binds its DOP853 and 32,768-replicate SSA manifests to one verified
FIR and the same sources. Each uses the packet grid and solver settings, the
registered case seed and a 10,000-reaction budget. The additional SSA ensembles
provide descriptive first-moment estimates. For affine hazards, taking
expectations commutes with the linear and constant terms of the drift, so the
first moments follow the affine ODE. Nonlinear hazards can depend on higher
moments, so applying an ODE to the means can give a different drift. This
correspondence concerns means and says nothing about individual paths or
fluctuations.

The competing-conversion panel verifies unchanged X survival, exact count
conservation and valid transport under the registered allocation corruption.
The Y, Z and joint comparisons fail at both registered times in each backend.
The joint CDF accumulates probability over the accepted `(X,Y,Z)` triples
ordered lexicographically. Its bound applies to prefixes of that total order.
Other multivariate sets or other orderings have their own distances.

## Replay guarantees

| Guarantee | Evidence and scope |
| --- | --- |
| Exact FIR identity | Both producers compile to identical canonical FIR bytes and SHA-256 for the registered case. Dual examples bind both profiles to the same verified envelope. |
| Byte-preserving readback | Both readers verify the producing profile's record and source, FIR, execution and payload bindings. The replay readback uses read-only public APIs in separate processes. |
| RNG known answers | The installed #39 witnesses check the published and profile-specific Philox vectors. Each runtime has its own stream domain. |
| Scoped native replay | Two fresh serial processes per installed backend verify result bytes and ordered event counts. The registered budget failure verifies category, completed count, failed replicate, binary64 clock word and applied events. Exact replay is scoped to the recorded installation, execution profile and numerical environment. |
| Independent-stream statistical agreement | The two installed #39 ensembles pass predeclared CDF bounds against common independent references. Each stream yields its own paths. |
| Bounded deterministic agreement | The Python DOP853 counts and observables stay inside the affine packet's predeclared error bounds. The record reader preserves the bytes produced by that run. |

The machine-readable replay receipt records original and repeated hashes,
ordered counters and settings, source and FIR bindings, RNG and numerical
environment, and comparison differences. Parallel execution is **NOT RUN**
because the installed profiles expose serial execution.

## Checked-in figures and local verification

[Scheduled addition](figures/scheduled-addition.svg) and the
[Python allocation control](figures/allocation-python.svg) were generated
from the locally installed macOS evidence run at
`920f657c1e0a3000d68148927081557d5d5375d2`, tree
`6f0fc2efbb9f34d867f8c797a8f105cc72fdbaa6`. The
[generation fingerprints](figures/fingerprints.json) bind the SVGs to their
data, references and bundle. The checked-in copies trim Matplotlib’s trailing
spaces. The receipt records the original artifact and checked-in hashes.
Hosted CI regenerates all nine SVGs.

| Local check | Result |
| --- | --- |
| Installed beta matrix and complete inventory | PASS, all 29 stages and all 682 inventoried paths |
| Native serial replay and reciprocal readback | PASS, 16 case/backend replays and 16 reciprocal receipts |
| Parallel replay | NOT RUN, serial profiles |
| Distribution figures, data, and the allocation control | PASS, nine SVGs and 23 plot-data CSVs |
| ODE reference packet and same-FIR demonstrations | PASS, all 60 accepted ODE comparisons and all three dual demonstrations |
| Repository checker, Python harness, package and P05 suites | PASS |
| Julia package and native P05 suites | PASS |
| Focused beta tooling checks, Ruff and strict mypy | PASS |
