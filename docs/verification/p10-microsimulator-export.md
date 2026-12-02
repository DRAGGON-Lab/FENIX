# Fixed-volume P10 MicroSimulator export verification

The [ratified export decision](../../spec/execution/proposals/ADR-MicroSimulator-Repressilator-Export.md)
covers the notebook's six-state repressilator in one stationary cell.
MicroSimulator revision `e296b18984439f41fba992e581d755dfd5af2ee7` was built on
arm64 macOS with CPU enabled and Metal and CUDA disabled. The native validator
and CPU loader accepted both the notebook Run and a Run with revised initial
counts and kinetics. The default CLI run completed 2,560,000 steps, reached
40,000 s, and wrote a final checkpoint with one cell. The native live-session
API also loaded the Run and advanced one step. The desktop GUI was **NOT RUN**.

Both Runs passed the six initial concentration and independent Euler-update
checks. The largest first-step count errors were 4.37e-6 molecules for the
notebook Experiment and 7.58e-6 molecules for the revised Experiment. The GFP
control passed its binary32 rounding budget at all 6,401 samples. Its largest
absolute difference from exact-arithmetic Euler was 0.000336 molecules. At
10 s, the reconstructed CPU, exact Euler, and continuous counts were
65.078784, 65.078774, and 65.051453 molecules respectively.

## P09 trace comparison

The verifier checked the accepted archive and its `single-cell-RK4-0.3125.csv.gz`
member against the [reference catalog](../../spec/oscillators/examples/positive-time/catalog.json).
It compared 8,001 samples per state at five-second intervals from zero through
40,000 s. Each value below is a maximum absolute count error divided by the
corresponding reference peak. The finest step passed the 5% limit, and the
maximum error decreased at each refinement.

| State | 1/16 s | 1/32 s | 1/64 s | Period difference at 1/64 s (s) | Amplitude difference at 1/64 s (molecules) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `m1` | 8.923% | 4.496% | 2.277% | +0.0672 | +3.261 |
| `m2` | 9.030% | 4.552% | 2.305% | +0.0702 | +3.071 |
| `m3` | 8.976% | 4.521% | 2.291% | +0.0670 | +3.942 |
| `p1` | 8.804% | 4.435% | 2.247% | +0.0670 | +3.475 |
| `p2` | 8.914% | 4.489% | 2.275% | +0.0669 | +4.144 |
| `p3` | 8.859% | 4.464% | 2.261% | +0.0704 | +3.749 |

Period and amplitude differences are CPU minus reference, averaged over the
last six complete cycles after 10,000 s. The JSON report records these
observations at all three steps. The separate
[FENIX native solver evidence](p10-native-integration.md) uses the P10 criteria.

## Reproduce

From the FENIX root, with the locked Python environment ready, create both
Run documents and obtain the accepted P09 archive:

```sh
work=$(mktemp -d)
export FENIX_MS_CHECK_DIR="$work"
fenix_src=spec/oscillators/examples/single-cell
uv run --project packages/python --locked --offline python - <<'PY'
import os
from pathlib import Path
from scripts.tests.test_export_repressilator import SINGLE, changed_experiment, read_pair

_, experiment = read_pair(SINGLE)
out = Path(os.environ["FENIX_MS_CHECK_DIR"]) / "changed.experiment.json"
out.write_bytes(changed_experiment(experiment).to_bytes())
PY
uv run --project packages/python --locked --offline python examples/export_repressilator.py \
  "$fenix_src/design.json" "$fenix_src/experiment.json" --output "$work/repressilator.run.json"
uv run --project packages/python --locked --offline python examples/export_repressilator.py \
  "$fenix_src/design.json" "$work/changed.experiment.json" --output "$work/changed.run.json"
python scripts/download_p09_reference.py "$work/p09-study.zip"
```

From the same working directory, use the Python interpreter from the
MicroSimulator environment for the verifier:

```sh
/path/to/microsimulator/python conformance/oscillators/microsimulator/verify.py \
  "$work/repressilator.run.json" "$work/changed.run.json" \
  "$work/changed.experiment.json" "$work/p09-study.zip" \
  --microsimulator-revision e296b18984439f41fba992e581d755dfd5af2ee7 \
  --report "$work/verification.json"
```
