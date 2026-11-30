# Proposed independent affine reference packet for #112

This packet accompanies the [proposed Python P05 ODE profile](../../spec/execution/proposals/ADR-P05-Python-ODE.md).
The matrix and expected values are candidates for explicit PI ratification.
The evaluators use only the Python standard library. Installed ODE acceptance
and the same-FIR demonstration are **NOT RUN** at the proposal stage.

[The matrix](matrix.json) fixes the seven cases, 17 grid rows, profile
settings, error bound, direct observable mappings and same-FIR witness.
Hexadecimal entries encode exact binary64 values, including the sign of the
zero-only time. Use the given rates as constant birth or first-order loss and
conversion parameters in the one-litre compartment. The initial values and
samples are total molecular counts. [Expected values](expected.json) retain
45 decimal places, with state and observable columns sorted by ID.

| Case | Grid in seconds | Purpose |
| --- | --- | --- |
| Birth | 0, 0.5, 2 | Positive-horizon SSA and ODE from the pinned dual wire witness |
| Immigration–death | 0, 1, 3 | Non-equilibrium scalar drift with initial count 3 |
| Conversion | 0, 0.5, 2 | One-for-one transfer with distinct state and observable IDs |
| Competing conversion | 0, 0.5, 2 | Unequal branch hazards and two distinct product columns |
| Zero death, late start | 0.5, 2 | Zero-rate limit and integration from time zero |
| Zero conversion rates | 0, 2 | Zero total hazard with distinct initial product counts |
| Zero-only signed grid | −0 | Initial state, exact time representation and zero RHS calls |

## Analytical solutions

Let `t` be the time, `x0, y0, z0` the initial counts, `a` a source rate,
`b` a first-order loss rate, and `k, ky, kz` conversion rates.

- Birth has `x(t) = x0 + a*t`.
- Immigration–death has `x(t) = x0*p + (a/b)*(1-p)` with
  `p = exp(-b*t)` for positive `b`. At zero loss the birth law applies.
- A single conversion has `x(t) = x0*exp(-k*t)` and
  `y(t) = y0 + (x0 - x(t))`.
- Competing conversions use `r = ky + kz`. With positive `r`,
  `x(t) = x0*exp(-r*t)`, `y(t) = y0 + (x0-x(t))*ky/r` and
  `z(t) = z0 + (x0-x(t))*kz/r`. At zero total rate the initial state persists.

The [verifier](reference.py) evaluates these expressions using Decimal
exponentiation and exact rational arithmetic with a Taylor approximation
for the survival factor. The rational path sums the positive series for
`exp(z)` through order 128 and takes its reciprocal. For each registered
exponent `0 <= z <= 2`, the first omitted term divided by
`1 - z/130` bounds the omitted tail. Both paths must agree at the
published precision before the verifier compares the result with the pinned
expected bytes.

## Replay and fingerprint

From the repository root, run the following commands with Python 3.12.

```sh
shasum -a 256 -c conformance/p05_python_ode/SHA256SUMS
python3.12 conformance/p05_python_ode/reference.py
```

The verifier also checks the unchanged P05 wire witness and canonical identity
files against their registered hashes. The proposed implementation will use the
original FIR envelope from that witness with both native Python profiles on
the birth grid ending at two seconds. The matrix pins the SSA profile, seed,
replicate count and budget for the descriptive ensemble uncertainty report.
The deterministic acceptance criterion applies to each registered state and
observable value as specified in the contract.
