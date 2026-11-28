# EP-05 bounded M1 acceptance — 2026-11-28

The human PI explicitly selected “Accept bounded EP-05 at this revision” when
asked to accept the fixed-population two-strain P08 sender–receiver profile in
Python and Julia, strict sensing-stage failure, and completion of the accepted
ten-case matrix at `d9238147733ee0369aaf6bf7b80302b1c9ee514e`. This decision
accepts the bounded native implementation and its independent integration gate.
[EP-05 #7](https://github.com/DRAGGON-Lab/FENIX/issues/7) ·
[Accepted revision](https://github.com/DRAGGON-Lab/FENIX/commit/d9238147733ee0369aaf6bf7b80302b1c9ee514e) ·
[Accepted P08 specification and references](m1-executable-acceptance.md)

## Evidence at the accepted revision

- **Integration PASS.** The native Python, native Julia, and independent
  conformance PRs landed in order as `7662e3c`, `f84245c`, and `d923814`.
  Each merge tree matches the final reviewed PR head, and each first-parent
  patch matches its PR. [Python #97](https://github.com/DRAGGON-Lab/FENIX/pull/97) ·
  [Julia #98](https://github.com/DRAGGON-Lab/FENIX/pull/98) ·
  [Conformance #99](https://github.com/DRAGGON-Lab/FENIX/pull/99)
- **Hosted verification PASS.** All 29 jobs across 11 workflows passed on the
  accepted revision, including M0/M1 regression, independent Python wheel and
  Julia archive installation, and the audit of all 307 accepted packet
  artifacts. The original acceptance review records integrated local M0/M1
  suites as **NOT RUN**. [Regression matrix](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46173634034) ·
  [P08 packet audit](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46173634030)
- **Scientific conformance PASS.** The installed runtimes produced exact
  canonical FIR model and identity bytes. The review verified result and
  manifest hashes and reciprocal readback receipts for all 80 runs. The
  comparator passed 240 four-state reference samples, 144 population-weighted
  balance samples, and 240 pairwise samples. The maximum state error was 6.06%
  of its allowed bound. The reviewed artifact archive SHA-256 was
  `82de9ba34346f57018fea4e71ece30e60294ddc763118994cd4a680953e35998`.
  [Conformance job](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46173634119/job/141067354541) ·
  [Hosted artifact](https://github.com/DRAGGON-Lab/FENIX/actions/runs/46173634119/artifacts/15275037244) ·
  [Native integration evidence](m1-native-conformance.md)

The profile uses fixed populations, intracellular counts per representative cell,
extracellular total counts, read-only Hill sensing and population-weighted
exchange. Negative nonlinear sensing stages fail explicitly. Completion evidence
covers the accepted ten-case matrix. Accepted methods and runnable examples are
documented in the [Python package](../../packages/python/README.md#bounded-m1-community-api)
and the [Julia package](../../packages/julia/README.md#bounded-m1-community-api).
Extreme-scale and near-depletion investigations remain in
[#100](https://github.com/DRAGGON-Lab/FENIX/issues/100). Oscillators, SSA,
population growth, empirical validity and package release retain separate gates.

After this record lands, reconcile [#32](https://github.com/DRAGGON-Lab/FENIX/issues/32),
[#33](https://github.com/DRAGGON-Lab/FENIX/issues/33),
[#35](https://github.com/DRAGGON-Lab/FENIX/issues/35), and the parent checklist
in [#7](https://github.com/DRAGGON-Lab/FENIX/issues/7) against this decision
before closing them. Historical receipts preserve their original reviewed
revisions and recorded statuses.
