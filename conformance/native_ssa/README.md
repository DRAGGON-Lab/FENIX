# Installed Python–Julia P05 conformance

The [#39 gate](https://github.com/DRAGGON-Lab/FENIX/issues/39) uses the
[ratified P05 contract](../../spec/execution/proposals/ADR-P05.md) and the
[pinned independent references](../ssa/README.md). The seven cases are
mathematical tests. The installed gate checks the two native implementations
against the same reference distributions and uses their separate Philox stream
domains.

## Reproduce

Start in a clean checkout of the revision to be tested. Use Python 3.12,
uv 0.11.29 and Julia 1.10.13. On Linux the runner uses a network namespace
through `sudo unshare`. On macOS it uses `sandbox-exec`.

```sh
mkdir -p artifacts
bash conformance/native_ssa/run.sh "$PWD/artifacts/p05-native"
```

The output directory must be new. Set `FENIX_SSA_PYTHON`, `FENIX_SSA_UV` or
`FENIX_SSA_JULIA` to the corresponding executable if needed. Dependency
preparation can use the network. The runner fingerprints the reference
manifest and all 21 files, exports sources from the exact commit, builds a
runtime-only Python wheel installation with hash-locked dependencies, and
instantiates the archive's locked Julia project in a dedicated depot. It
loads Fenix during preparation so Julia can fetch platform-specific lazy
dependencies before network isolation.
Production, witnesses, reciprocal readback, mutations and the independent
comparisons run with networking disabled. The original package and regression
workflows continue to run separately.

## Evidence

- The two producers independently author and compile all seven cases. The
  raw exports include the committed sources, execution settings, FIR envelope,
  canonical FIR bytes and result and manifest bytes. Both readers reconstruct
  the expected sources, settings and FIR from the case and producing profile.
  Installation receipts corroborate the loaded build and numerical environment
  within this run.
- The identity controls reverse declaration order and refresh the Experiment
  binding, then compare the changed source references and stable FIR
  identity. They also exercise stale revisions, standalone FIR validation,
  incorrect producer correspondence, a changed reaction rate and settings
  independence.
- The raw-artifact comparator uses only the Python standard library. It checks
  integer support, initial conditions, monotonicity where applicable,
  conservation, observables and counters. The six stochastic cases provide
  196,608 replicates per backend. Absorption is checked separately at zero
  budget. `statistics.json` retains all 38 rows and maxima with empirical and
  analytical moments and the prespecified DKW bounds.
- The reciprocal receipts cover both successful records and portable preflight
  failures from malformed input or stale binding. A deterministic native
  budget failure completes one replicate and commits one reaction on the
  failed replicate. The signed-grid case exercises negative zero and the
  maximum unsigned 64-bit budget. Mutations cover both hash rejection and
  failures that survive rehashing.
- A separate competing-conversion control rotates the fixed six-of-twelve bit
  mask `0x03f` by replicate ID. Each successive conversion uses the next mask
  bit to allocate its product. The control retains X and counters, updates the
  direct observables and computes a new result hash. Both readers accept it.
  The independently verified X comparisons stay identical and the Y, Z and
  lexicographic joint comparisons fail at both registered times. The control
  sits outside the 38 primary comparisons.

The artifact retains raw records, installation and reference fingerprints,
witness routes, mutation outcomes, stage logs, a `PASS`, `FAIL` or `NOT RUN`
status for each stage, and a commit- and tree-bound inventory of file sizes and
SHA-256 hashes. The runner also inventories partial evidence on failure. A
fixed-seed retry uses the same revision, environment and settings. The
scientific and engineering reviews apply to the exact hosted head. Human
review and manual merge govern issue acceptance.


For [#40 beta evidence](../../docs/verification/p05-beta/README.md), add
`--beta` before the new output directory. The opt-in stage reuses these
installations for the ODE packet, serial native replay and reciprocal
readback, and exports scientific figures using the locked plotting project.
The GitHub installed matrix exercises this mode.
