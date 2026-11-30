# Bounded ADR-P05 ratification

The human PI replied “yes I ratify bounded ADR-P05 and accept its reference”
in response to the final [ratification packet](https://github.com/DRAGGON-Lab/FENIX/pull/109#issuecomment-7273453857).
The decision is tied to [reviewed revision `84657a7`](https://github.com/DRAGGON-Lab/FENIX/commit/84657a7aa1e296de509f0c79cd64f75de32bb2e1)
and Git tree `b4d75597c71b829b94b1a9afae895aa78d9374f3` on
[PR #109](https://github.com/DRAGGON-Lab/FENIX/pull/109).

## Accepted scope

The decision ratifies the [bounded direct SSA contract](../../spec/execution/proposals/ADR-P05.md)
for a single fixed-volume, well-mixed compartment, with zero-order sources,
first-order sinks, one-for-one conversions and scheduled positive count
additions. It includes the declared count, resource, numerical, RNG and
replay boundaries, the additive wire and identity contract, and the
[reference packet and prespecified statistical protocol](../../conformance/ssa/README.md).
The scope retains the canonical SSA-only FIR and the mathematical
dual-capability variant. Installed ODE execution of a P05 FIR requires
the separately reviewed backend bridge described in the ADR.

The acceptance record preserves the reviewed files and their original
proposal labels. The status of the exact reviewed contents is ratified by
this decision. Existing deterministic contracts and their evidence retain
their original scope.

## Verified evidence

The SHA-256 of the 21-entry [reference checksum manifest](../../conformance/ssa/SHA256SUMS)
is `63193a726c4999594a4b0877c6feb3524dda4c02623a6f11ef260718668fbc7a`.
The manifest binds the ADR, analytical fixtures, verification sources and
wire and RNG witnesses. Independent scientific review recomputed all 273
competing-conversion masses and checked the power calculations for the
38-comparison DKW design. Independent engineering review verified the
canonical byte and digest witnesses, the structural negatives, RNG
boundaries and deterministic contract preservation. Both reviews passed
with zero blocking findings.

**PASS** for all 38 hosted jobs across 15 workflows on the reviewed revision.
The [reference job](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46323372618)
verified both analytical evaluators, the RNG and boundary audits, the
checksums and the independent identity checks. The
[installed P10 regression](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46323372560)
also passed.

Native SSA and native distributional conformance were **NOT RUN** at
ratification. After the ratified contract lands and
[#36](https://github.com/DRAGGON-Lab/FENIX/issues/36) is reconciled, the native
Python [#37](https://github.com/DRAGGON-Lab/FENIX/issues/37) and Julia
[#38](https://github.com/DRAGGON-Lab/FENIX/issues/38) issues retain their
own implementation and review gates.
