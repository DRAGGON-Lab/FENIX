# Native Python P10 implementation verification

The implementation follows the [P10 ratification](p10-ratification.md) and
preserves the exact four reviewed runtime schemas. The native package uses the
existing locked runtime dependencies. The public API and reproduction commands
are in the [Python package guide](../../packages/python/README.md#native-p10-oscillators).

| Result | Verification |
| --- | --- |
| PASS | Locked Python environment, repository checker and six harness tests |
| PASS | 37 focused oscillator specification tests |
| PASS | 88 M0 tests, two native content tests, three committed-document tests, three FIR tests and 16 M1 tests |
| PASS | 11 native P10 tests covering the 68 applicable native catalog rows, exact FIR bytes, source and map checks, portable signed zero and exact counters, solver failure paths, and capture/readback call counts |
| PASS | Ruff lint and formatting checks, strict mypy and Git whitespace check |
| PASS | Offline wheel build and clean runtime-only installation. From outside the checkout, the package loaded from the new environment and passed 88 M0, 16 M1 and 11 P10 tests |
| PASS | Both installed example scripts completed the 80,000-second horizon and exported 16,001 verified samples each |
| NOT RUN | Hosted checks for this implementation before PR creation |
| NOT RUN | Reciprocal installed readback, complete independent native numerical matrix and installed Jacobian comparison in the separate integration gate |

Local environment used Python 3.12.16, uv 0.13.10, NumPy 2.5.5 and SciPy 1.18.1
on macOS arm64. The clean wheel test exported locked runtime requirements with
`uv export --locked --no-dev --no-emit-project`, installed them with
`uv pip install --require-hashes`, installed the wheel with `--no-deps`, and
ran the same unittest suites using the new environment's `python -I`. The
optional development validator was absent in that environment.
