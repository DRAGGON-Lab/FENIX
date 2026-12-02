# FENIX architecture — approved v0.1 design baseline

**Current implementation status:** Both independently installable packages implement the bounded M0 production–degradation path: immutable BioIR documents, native FIR compilation and P03 identity, native ODE execution, and P07 source-linked results/manifests. Python uses SciPy DOP853/Radau; Julia uses SciML Tsit5/Rodas5P. The independent native FIR gate (#28, PR #73) and PI-accepted ODE scientific gate (#29, PR #74) are merged. These gates cover approved references, not exhaustive validation or biological validity. The [bounded M0 repository alpha](docs/verification/m0-alpha/README.md) adds executable examples, installation proofs and benchmark receipts; the PI accepted this bounded repository alpha at revision `566ba94`. The [ratified P06 matrix](spec/compatibility/compatibility-matrix.json) governs the bounded stable candidate. The #44 release decision and registry publication have separate approval gates.

Both packages deliver the fixed-population, two-strain P08 sender–receiver profile.
The native implementations and independent integration gate merged at
`d923814`. The PI formally accepted the bounded profile at that revision,
including strict sensing-stage failure and completion evidence over the
accepted ten-case matrix. See the [EP-05 acceptance record](docs/verification/ep05-m1-acceptance.md) and
the runnable [Python](packages/python/README.md#bounded-m1-community-api)
and [Julia](packages/julia/README.md#bounded-m1-community-api) examples.

Native P10 adds two deterministic templates under the bounded oscillator
contract. The single-cell template has six expression states. The three-strain
template has 18 states, including intracellular signaling counts per
representative cell and total counts in a shared extracellular medium. Python
uses SciPy DOP853 and Radau. Julia uses SciML Tsit5 and Rodas5P. Its
`SciMLExecutionSpec.maxiters` defaults to `1_000_000` and independently limits
iterations alongside the RHS evaluation budget. Both budgets belong to
execution configuration, outside the FIR identity. Both backends support
source-linked readback of the original transport bytes.
[P10 integration evidence](docs/verification/p10-native-integration.md)

## Target architecture: information and runtime boundaries

```text
Python BioIR Design + Experiment -> native Python compiler --+
                                                             +--> canonical FIR --> capability validation --> native solver
Julia BioIR Design + Experiment  -> native Julia compiler ----+                                         \--> results + run manifest
         ^                                       ^
         +---------- shared versioned specification and independent scientific conformance -----------+
```

- **BioIR Design:** reusable biological components, typed functions, identities, nested compartments and immutable committed revisions. Can represent biology beyond initially supported mathematical profiles.
- **BioIR Experiment:** immutable scenario referencing an exact design revision/digest. Includes parameters, initial conditions, media, interventions and semantic observables.
- **FIR:** immutable resolved mathematical model (states, rates, reactions, propensities where supported, equations, units, assumptions, interventions, observables, capabilities). ODE/SSA share one FIR model identity. Nonsemantic author metadata and execution settings are excluded.
- **ExecutionSpec:** solver, tolerances, time grid, randomness, replicates and limits; does not affect FIR identity.
- **RunManifest and typed results:** lightweight, versioned execution/provenance record for every run, plus optional archival bundles.
- **Optional post-core interfaces:** standards export, data binding/inference, biological/parameter optimization, sensitivity and spatial/hybrid/individual-cell profiles.

## Normative constraints

- Time seconds, volume litres, molecular count-space; intracellular deterministic counts are **per representative cell**, extracellular counts are **totals**. No implicit count/concentration/population conversion.
- FIR digest is SHA-256 over **FENIX-normalized RFC 8785/JCS** canonical semantic JSON, subject to ratified numeric/Unicode/order rules.
- Do not promise general algebraic equivalence of differently encoded expressions. Do not serialize executable Python/Julia callbacks.
- Explicitly reject unsupported biological capabilities; do not silently approximate.
- Python SciPy and direct Julia SciML ODE target M0. Restricted direct SSA follows deterministic parity and requires a separately approved eligibility profile; statistical, not bitwise, parity.
- Scientific verification: schemas/types, analytical/mathematical evidence, numerical tests, and empirical evidence when predictive biological claims are made.

## Boundaries

Two standalone packages in one monorepo. Python must not import Julia; Julia must not require Python. Mandatory standards dependencies, a GUI, database, hosted backend, Catalyst or Docker Compose are explicitly out of scope. The [P06 decision](docs/verification/p06-ratification.md) records the independent package identifiers and version policy.

## Governance and current risks

**Historical contract and pre-implementation gates:** ADR-P01 is ratified for the M0-compatible BioIR subset, and the human PI accepted its [92 registered reference expectations](docs/verification/ep01-p01-reference.md#human-pi-acceptance-recorded). That bounded fixture decision does not approve native implementations, exhaustive input validation, compiler/solver correctness or future BioIR semantics. ADR-P02 FIR schema/capabilities and ADR-P03 canonicalization rules are ratified for M0; the bounded canonicalization reference vectors are accepted, while independent FIR semantic validation and native implementation approval remain outstanding. P04 ODE sampling/tolerances/failures are ratified for M0; native solver implementation review remains separate. P07 M0 source-linked results/manifests and bounded candidate expectations are ratified at reviewed revision `bc662d3`; [native implementation approval remains separate](docs/verification/ep02-p07-ratification.md). Subsequent decisions are recorded in the decision register.

Only a human-approved ADR may change biological mathematics, contract meaning, units, capabilities, canonical hashes or golden references. Agents implement scoped, independently testable changes; passing smoke tests cannot be described as biological conformance. See [docs/approved-decisions.md](docs/approved-decisions.md).
