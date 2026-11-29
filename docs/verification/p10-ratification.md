# Bounded P10 oscillator ratification

On 28 November 2026 the PI directed implementation of the approved plan
*FENIX P10 ratification and native repressilator delivery*. The instruction
was to read the approved plan and “implement it.” The plan identifies the
reviewed and landed revisions and directs this ratification record before
native delivery.

- Reviewed [PR #103 head](https://github.com/DRAGGON-Lab/FENIX/commit/6cb66ff9cb4b884706b3ba7fe760b1f198212023) at `6cb66ff9cb4b884706b3ba7fe760b1f198212023`.
- Landed [main merge](https://github.com/DRAGGON-Lab/FENIX/commit/973a50bd7a943d32aa2bf9d52197e7c5b2e42a3e) at `973a50bd7a943d32aa2bf9d52197e7c5b2e42a3e`.
- Both revisions resolve to Git tree `5be0d9bfbac0ef0ee046be14d057b8c3f8040a10`. Verification used a clean worktree of the landed revision.
- The [exact-head Codex review](https://github.com/DRAGGON-Lab/FENIX/pull/103#issuecomment-7247225406) completed with zero findings. All 34 jobs across 11 workflows passed at each revision, including M0/M1 regressions and standalone installation. [Reviewed jobs](https://github.com/DRAGGON-Lab/FENIX/commit/6cb66ff9cb4b884706b3ba7fe760b1f198212023/checks) · [Landed jobs](https://github.com/DRAGGON-Lab/FENIX/commit/973a50bd7a943d32aa2bf9d52197e7c5b2e42a3e/checks)

## Decision and scope

Ratify [ADR-P10](../../spec/oscillators/ADR-P10.md) and the bounded contract in
the [decision packet](../../spec/oscillators/decision-packet.md). This covers
the two closed oscillator templates, BioIR and FIR version `0.3.0`, exact
source and producer correspondence, canonical model and identity bytes,
result and manifest transport, the SciPy and SciML oscillator execution
profiles, and the [81 literal catalog expectations](../../spec/oscillators/catalog/catalog.json).
The catalog also retains legacy observations, study controls and independent
reference illustrations. The P09 mathematical and numerical-domain rules
continue to govern the templates.

Accept the [native conformance criteria](../../conformance/oscillators/p10/README.md)
for the 16 primary, 24 control and 44 component runs. Primary trajectory error
must be at most `1e-5 * max(1, peak absolute reference count)` per state.
The cycle bounds are 0.005 relative period, 0.01 relative amplitude and 0.01
cycles for phase, with the P09 stability checks and non-sustained control
outcomes. Weighted signal inventory uses the pinned reference quadrature
residual plus twice the population-weighted sum of state bounds, with medium
weight one. The analytical components use their accepted sample and weighted
conservation bounds. At both asymmetric probes, compare each Jacobian entry
against the Decimal reference using
`abs(J_native - J_ref) <= 1e-14 s^-1 + 1e-12 * abs(J_ref)`.
The SciML method settings include `maxiters=1_000_000`.

This ratifies the specification and reference obligations. The historical
proposal and evidence receipts retain their original bytes and status labels.
The [live specification index](../../spec/README.md) points to this decision
for current approval status.
Native implementation, installed reciprocal readback, numerical conformance,
integration and human acceptance remain outstanding on
[#84](https://github.com/DRAGGON-Lab/FENIX/issues/84).

## PI amendment to the SciML iteration budget

The PI explicitly approved researcher-configurable `maxiters` for P10 SciML
execution. This supersedes the fixed-value interpretation of the earlier
setting. The default and the accepted numerical-matrix setting are both
`1_000_000`. A native run accepts positive integers within the backend's native
iteration range, uses the configured value for its single solve attempt, and
records it as an exact integer in `backend.solver.options.maxiters`. Reaching
the limit is an explicit execution failure. The RHS budget remains independent.

Both readers preserve positive exact integer budget tokens, including portable
records whose budgets exceed the receiving runtime's native execution range.
This amendment applies to the P10 SciML execution profile. Execution budgets
are outside mathematical FIR identity. The reviewed specification, schemas,
references and numerical thresholds retain their recorded fingerprints.

## SHA-256 evidence

The downloaded ZIP digests matched the GitHub artifact metadata. For each
strict inventory, all 141 source fingerprints matched Git blobs and all 90
study fingerprints matched archived bytes. Both inventories matched the
original P09 archive, trace members and retained sample files. The retained
CSV headers and four rows per primary case matched the pinned trace bytes.
The comparison reports contain 84 passing study runs and four passing
backend/probe Jacobian comparisons.

| Evidence | Reviewed SHA-256 | Landed SHA-256 |
| --- | --- | --- |
| equation-audit ZIP | [`b394580175fdd0d9eae301de0acf133f60a568ddfdacff22086a486518f47481`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284202271) | [`eeb5dd9ce89053bb6a56a3e3669d8cbb163d294b1a4772747e3b08fdbd74808a`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15285133032) |
| legacy-julia ZIP | [`90193015f868aae5dd6c4b3164bbb75e2db097c74e2625dad11177a0205d9191`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284028458) | [`f2c97de8106c8626db77e3024961e8843f6c1b18045fcaaa675ddbdb545effb0`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15285394239) |
| legacy-python ZIP | [`031f946b53880ae86d2b4174c56a1502cb98469c5874982efaa616d8f0943c9c`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15283608257) | [`e05d839d50c5c6b99d2d063da34ccf1ea6945db935b5afe2b5dcd299d4216bbf`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15284929835) |
| rejection-evidence ZIP | [`5db08093a3ed4b17921de12d054555d3a7d81da52f02dc93749e860c35f3c15a`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284412313) | [`01307a0bd25cfb2ce6c43da828082c2895b829c73ded3f07764c6aa1e066a651`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15285409092) |
| strict-study ZIP | [`6a7915d8a83cd1f221345d043114194fe6ec65dc5d76fdaa110732d106695e0d`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284128893) | [`6fc1c038467ce70d521cda5bc8b944300ccd0240a3cb31d065ab3e33f4835894`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15285996591) |
| study-controls ZIP | [`7e702d861b8b5330aa4a09240b0f3de2b35a66ecd721dbc0276a0be2cb51c57c`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284417239) | [`3187873e6c5794fc78871373c9f252743980f93591ed478c5e75d4587a8a841c`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15286196001) |
| wire-structure ZIP | [`af2a2c6dba55c5676fe3148daa1422636eaf67932c708cc35cb991ffefff4a34`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46197183285/artifacts/15284137620) | [`b693553dc1ea2b2503f20165505bda4c7429c0f34bf431e82606085e3eb8bde7`](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46200717315/artifacts/15285309236) |
| Strict inventory | `76e739ab83319b586fd2cfdde49e75bfdbff703e7978eaf57977b3eec12bdc44` | `1420430f6087f33834f0e65804f50cad784b2586be7c2a257bda34d9934a43f1` |

| Identical source or P09 input | SHA-256 |
| --- | --- |
| ADR-P10 | `2b39c31ad3f7e8dc5f2f983a422ee663aa98d8fd1753bb0187c6a2530dcde61b` |
| P10 decision packet | `5b32ab298fec549c55c06c285d7d82dfbbabe0c6bb4c1d3a35bc605c640ed675` |
| P10 literal catalog | `e6ffa823722d4bd0e972d5311175f7e88cbb9ae88ed33c14d401664615142c0a` |
| [Original P09 ZIP](https://github.com/DRAGGON-Lab/FENIX/actions/runs/45906236546/artifacts/15156939979) | `acb17cc28b94a003de21cd496047ac488d8e2109d4c16ee18f73915838269237` |
| Single-cell RK4 trace | `4b9cc55a2931cb1efa6fa38524e27ad52fafab44267c4220d5ff7b732ecf9871` |
| Three-strain RK4 trace | `601f84c7494af03c67a2ae4bbb4d99dd83f7005a9e73b85dd31b9a4391d5ef4f` |
| Single-cell retained samples | `2331dd40fc0877d9668bfd26749c9f5ca10754f1dfe7f819adbb4fc4db162d15` |
| Three-strain retained samples | `1db419210b256716f9cec48fa1ee16197283e10fa447dda62402d03bb577efee` |
