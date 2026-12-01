# ADR-P06 — Independent package and wire compatibility

**Status: RATIFIED.** The [decision record](../../../docs/verification/p06-ratification.md)
identifies the review pair for #41. The
[machine-readable matrix](../compatibility-matrix.json) is the active declaration.
Their source baseline is main at `cffe535ba797b7cb8667f36b97445f5c98628ee7`.
This proposal implements decisions D02, D11, D12 and D25 in the
[decision register](../../../docs/approved-decisions.md).

## Version and installation policy

The proposed first stable candidates both carry package version `1.0.0`:
Python distribution `fenix-bio`, import `fenix`, and Julia package
`Fenix`, UUID `b4f55250-ad5c-424b-a32f-effb8741a28b`. Each package versions
its documented public API independently. Increment major for an incompatible
public API or support change, minor for a backward-compatible addition and patch
for a backward-compatible correction. Record the supported rows and evidence
for each package release independently. A package can add a wire version in a
minor release while retaining its existing supported rows.

Design and Experiment use their declared BioIR schema versions. FIR schema
and canonicalization each carry a separate version. Result, manifest and
execution-profile versions are also separate. The package version makes no
inference about compatibility with any version of these formats. Match the
exact kind, version and applicable template or profile under the referenced
contract. A new schema version or identity normalization requires its own
reviewed wire contract, migration policy if applicable, and independent
evidence. There is no implicit migration or fallback. Retain approved canonical
bytes and digest rules for existing rows.

The initial reference environment is the x86-64 Ubuntu 24.04 GitHub Actions
runner with CPython 3.12.13, uv 0.11.29 and Julia 1.10.13. Record the runner
image, platform, toolchain and effective resolved dependencies with each
verification. Report macOS as supplemental evidence. Package resolver ranges
and the reference environment serve distinct purposes. Maintain the existing
runtime compatibility ranges for these candidates. Use the hash-locked Python
runtime export and the locked Julia conformance environment for reference
verification. Standalone installs use the Python wheel and a Julia source
archive with its own project and locked dependency environment. Native
execution and readback require only the corresponding language and its
dependencies.

## Meaning of the candidate matrix

An execution row binds the named family, wire set, producing package, backend
profile and allowed method. The family terms retain the scope of their
ratified contracts. `readers` lists the languages that verify the producing
profile's original results and manifest against their bound inputs. In
particular the M0 Julia reader verifies Python M0 records, while the Python M0
reader rejects Julia M0 records. Both languages verify peer records for M1,
direct SSA and P10. The P05 DOP853 bridge has distinct execution and record
types and a Python reader. Record transport preserves original bytes. Execution
and readback are separate operations, and the readers retain each contract's
status and diagnostic behavior.

Only explicitly listed combinations are candidates for the initial stable
release. Preserve the bounded M0 production–decay, fixed-population M1,
serial P05 direct SSA, eligible unscheduled dual P05 DOP853 and two P10
deterministic templates. The cited independent evidence governs numerical,
statistical and domain limits. Exact SSA replay concerns the recorded serial
profile and environment. Cross-language SSA verification covers identity,
records and statistical agreement. The candidate adds no scientific
interpretation or experimental validation.

## Implementation and verification after PI ratification

1. Update package metadata and regenerate affected locks with uv and Julia
   Pkg. Check the Python package lock, the notebook lock containing a path
   dependency on `fenix-bio`, and the Julia ODE conformance manifest containing
   a path dependency on `Fenix`. Inspect generated diffs for unrelated
   resolution changes and preserve the locked dependencies.
2. Drive language-only distribution smoke jobs from the approved matrix.
   Use the wheel and source archive from the exact revision being tested.
   Verify distribution identity on a clean Python install and check Julia
   package identity and load path in an isolated depot and project.
   Exercise each execution row with its existing bounded fixture in the
   corresponding installed package. Test listed readers against the original
   captured bytes with the source-bound native readers.
3. Exercise unlisted versions and profiles at the applicable native entry
   points. Use well-formed mutations of supported fixtures to challenge the
   BioIR, FIR schema, canonicalization and record versions independently.
   Exercise methods or execution profiles outside the row, the absent Julia
   P05 ODE route and both unsupported readback combinations. Assert the
   contract-specific rejection and ensure no solver runs during readback.
4. Run the repository harness, package suites and the existing independent
   FIR, ODE, M1, P05 and P10 gates. Bind results to package artifact hashes,
   dependency locks, source commit and tree. Record PASS, FAIL or NOT RUN
   for each gate and carry the evidence into #43 and #44.

The package version changes and support declaration require approval of the
review pair. The optional archive contract is reviewed separately in #42.
The initial release requires the independent installation and conformance
results and separate PI approval in #44. Registry publication, wire migration
and added scientific profiles are outside #41.
