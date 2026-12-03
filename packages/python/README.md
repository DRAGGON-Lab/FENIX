# Native Python FENIX

Provisional distribution `fenix-bio`, module `fenix`, version `0.0.0`, pending
package governance ADR-P06. Python 3.12+; the runtime JCS dependency is `rfc8785>=0.1.4,<0.2`. Julia is not required.

## M0 biological authoring

`fenix.authoring` projects one fixed-volume `Strain` with one component into
the native M0 BioIR documents. Construct a `MolecularComponent` or `Protein`
with its `ConstitutiveProduction` and `FirstOrderDecay` functions, then pass
it to `GeneticNetwork(..., components=[gfp])`. Declare `NoGrowth()` on the
chassis. The functions bind to the component's amount port by default.
Supply rates as native `ParameterAssignment` values in `molecule/s` and
`1/s`. Supply the initial count in `molecule` through the component's
`initial_count` or one native `InitialCount` in `Conditions.intracellular`.
For observations, use `strain.port(gfp.id)` with explicitly declared ports
or `gfp.amount` with a typed protein.

`Sample.from_strain(..., profile="m0", design_id=..., design_revision=...)`
uses the sample ID as the Experiment ID. `commit_design(sample)` returns the
native Design, and `commit_experiment(sample, design=design, observations=...)`
links the supplied Design after checking its identity. Use a new source revision
when replacing a committed scientific definition. Native `replace_content`
checks the revision against its predecessor.

An `Assay` accepts one sample, a shared observation list, and a `Simulation`
with `backend="scipy"`, method `DOP853` or `Radau`, observation times in seconds,
and explicit `rtol`, `atol`, `max_step` and `max_nfev`. `assay.run()` returns
immutable measurements ordered by time and declared observation. Each row
represents a molecular count per representative cell with replicate index zero.
If any stage fails, `AssayRunError` carries the sample ID, stage, and original
diagnostic. The previous successful snapshot remains available.

After a successful run, inspect `assay.last_run.experiments[sample.id]` and its
`source_design`, `assay.last_run.firs[sample.id]`, and
`assay.last_run.records[sample.id]`. The native record retains the manifest
and result bytes for `fenix.results.RunRecord.from_json`.

Run the [GFP authoring example](../../examples/m0/authoring.py) with the
installed package. Pass `--method Radau` to select the other solver.

```sh
python -I /path/to/FENIX/examples/m0/authoring.py
```

From the repository root, run the authoring tests against the native sources,
FIR witnesses, and approved P04 numerical references.

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_authoring -v
```

## P10 repressilator authoring

Use `Molecule("id", type=MoleculeType.RNA, functions=[...])` to define a
molecule and `GeneticNetwork("id", molecules=[...])` to assemble the network.
`MoleculeType` includes DNA, RNA, protein, chemical and complex. An optional
`sbol_uri` records the identifier of a specific SBOL Component on the Python
molecule.

In the single-cell P10 notebook, each DNA molecule owns a
`HillTranscription()` function with a protein density input and a required
RNA amount output. Each RNA molecule owns `Translation()`, with its own
amount as the input and a protein amount as the output. RNA and protein
each own a `Decay()` function with a `decay=(value, "1/s")` binding.
Decay targets its owner. The adapter projects each transcription and RNA
decay pair, and each translation and protein decay pair, onto the existing
P10 gates. Initial counts and observations address the six expression
states. SBOL links stay on the authoring objects.

Construct each `MolecularComponent` with its functions, including each
equation's `Params`, then assemble a `GeneticNetwork` from those components.
`Transcript` and `Protein` are molecular components with built-in ports.
To refer to a component before constructing it, use a local
`PortRef(None, component_id, port_id)`. Commit resolves it within the strain.

`GeneticNetworkBuilder` also accepts complete components and supports adding
functions after registration. Each `build()` returns an immutable snapshot
in registration order.

Call `network.draw()` to render the authoring network as an inline SVG in
Jupyter. The returned `NetworkDiagram` exposes the SVG string as `.svg`, and
`network.draw(path="circuit.svg")` also writes it to disk. Install
[Graphviz](https://graphviz.org/download/) and ensure its `dot` executable is on
`PATH`. Use `network.to_dot()` to export the graph without Graphviz.

Both methods accept `show_decay=True` to display decay arrows to ∅. Pass
`owner_id="cellA"` for explicit owner references when the molecules lack a
common declared compartment. Local port references resolve within the network.

For a sample's strain overview, call
`GenomicNetwork.from_sample(sample).draw()`. Select a strain to view its
molecular graph. Call `draw(show_internal=True)` to see the molecular networks
and cross-strain interactions in the overview. Pass
`layouts={"cellA": ("gene1", "gene2", "gene3")}` to declare ordered DNA molecule
IDs for a strain. The layout uses only its declared IDs. Both modes return
self-contained notebook HTML. Pass `path="strains.html"` to save it.

Pass `glyphs=True` to either `draw()` method to include embedded SBOL Visual
3.0 glyphs. FENIX uses local assets and selects molecular glyphs by molecule
type. It selects promoter, CDS and terminator glyphs from explicitly authored
ontology roles. The expanded strain view draws declared DNA order along a
backbone. Saved SVG and HTML carry the glyphs with them.
[SBOL Visual specification](https://sbolstandard.org/visual-specification/version-3.0.0/)
· [Packaged glyph attribution](src/fenix/authoring/glyphs/README.md)

Install the `fenix-bio[sbol]` extra for SBOL3 export. For a checkout use
`uv sync --project packages/python --locked --extra sbol`. Call
`network.to_sbol(namespace="https://example.org/circuits", path="circuit.xml")`
on a `GeneticNetwork` or a `GenomicNetwork`. The method validates the pySBOL3
Document, returns it, and optionally writes RDF/XML. Use an HTTP(S) namespace
that identifies your export. Molecule definitions and features use
strain-scoped URIs. Supplied external SBOL component references travel as URIs.
Inside the export namespace a reference must resolve in the document.
Supply absolute ontology URIs using `Molecule(..., sbol_roles=(role_uri,))` for an
authored local definition. A molecule that uses an external `sbol_uri` references
that definition directly and leaves its roles to the referenced document.
Use `file_format="turtle"` or `file_format="ntriples"` to write those RDF formats.
The default writer emits RDF/XML. The exporter validates and serializes the
document before replacing the destination.
Community interactions come from the sample's gate, synthesis, loss and
transport declarations. Only explicitly ordered DNA pairs receive
`precedes` constraints. The SBOL document describes topology. Keep the
native Design, Experiment and FIR for resolved kinetics and initial counts.
See the [SBOL 3.1 data model](https://sbolstandard.org/datamodel-specification/version-3.1.0/)
and [pySBOL3 validation](https://pysbol3.readthedocs.io/en/latest/validation.html).

Run the graph and SBOL readback tests with Graphviz on `PATH`:

```sh
uv run --project packages/python --locked --offline --extra sbol python -m unittest discover -s packages/python/tests_native_authoring -v
```

The earlier authoring form combines production and decay in one function
on each expression state. Give each transcript a
`HillRepressed()` equation with a protein's `.density` as its `input` and
`basal`, `induced`, `threshold`, `hill_n` and `decay` scalar bindings.
Give each protein a `LinearWithDecay()` equation with its transcript's
`.amount` as its `input` and `rate` and `decay` bindings. The `output`
defaults to the owning component's amount. You can also bind it explicitly
to that same amount. Use explicit `(value, unit)` pairs for scalars.

`OscillatorSample.from_strain(...)` resolves local ports to the containing
strain for functions, initial counts, and observations. It assigns the
`cell` owner role and begins the state mapping at the lexicographically first
transcript ID, then follows the repression ring. Pass `first_transcript` to
choose where the mapping starts. Existing authoring with a complete explicit
set of strain and component roles is also supported.

The same bindings work with inline equations. For example, create
`rate = Symbol("rate")`, `input_port = Symbol("input")`,
`decay = Symbol("decay")` and `output_port = Symbol("output")`, then use
`equation=rate * input_port - decay * output_port`. Commit recognizes the
exact expression structures of the P10 laws and validates their port roles and
units. The adapter derives the gate and parameter declarations for the Design
and places the scalar assignments and initial counts in the Experiment. Errors
in an equation or its bindings identify the owning component and function.

The explicit `OscillatorSample` constructor also supports
`repressilator.single_cell.v1` and `repressilator.three_strain.v1` with
`NotGate` declarations. The community template declares a fixed-volume
`Medium`, signal synthesis and loss, and both directions of transport between
each intracellular signal pool and its medium pool.

With the explicit constructor, `OscillatorParameter` declares each parameter's
role, unit, and basis. `OscillatorConditions` supplies separate values and
units, owner-scoped initial counts, and fixed populations for the community
strains. A component may supply its count through `initial_count`. Supply a
count once per component. The native P10 constructors validate topology, exact
bindings, quantities and assignment completeness.

Use the same `commit_design`, `commit_experiment`, `Assay`, and `Simulation`
entry points as M0. The resulting native P10 Experiment exposes its Design
through `experiment.design`. Measurements carry the native
`representative_cell` or `environment_total` count basis. The
[single-cell notebook](../../examples/notebooks/single_cell_circuits.ipynb) and
[three-strain notebook](../../examples/notebooks/community_oscillators.ipynb)
show the topology in Python and check the native bytes against the accepted
P10 witnesses.

## Native M0 BioIR content

`fenix.bioir` provides immutable, keyword-only dataclasses for the ratified
[P01 M0 subset](../../spec/bioir/proposals/ADR-P01.md). `DesignContent` and
`ExperimentContent` are **uncommitted content objects**. Construction validates
native values and local references. `to_dict()` returns fresh dictionaries/lists;
`to_json()` emits ordinary JSON with `allow_nan=False`, preserving declaration
order and accepted numeric values without sorting or normalization.
Successful construction or serialization does not establish committed document
validity. In particular, an Experiment can carry a syntactically valid but
incorrect Design digest when using the content-only API. Use the committed document API below to verify identity.

```python
from fenix.bioir import (
    Compartment, DesignContent, DesignReference, ExperimentContent, Function,
    InitialCount, Observable, Parameter, ParameterAssignment, Port, PortReference,
    Quantity, Species,
)

target = PortReference(species="x", port="amount")
design = DesignContent(
    id="production_decay", revision=1,
    compartments=(Compartment(id="cell", volume=Quantity(value=1e-15, unit="L")),),
    species=(Species(id="x", compartment="cell", ports=(Port(id="amount"),)),),
    parameters=(Parameter(id="alpha", unit="molecule/s"), Parameter(id="beta", unit="1/s")),
    functions=(
        Function(id="production", kind="constitutive_production", target=target, parameter="alpha"),
        Function(id="decay", kind="first_order_decay", target=target, parameter="beta"),
    ),
)

# Syntactically valid placeholder only: this API cannot commit or hash a Design.
claimed_reference = DesignReference(id=design.id, revision=design.revision, digest="0" * 64)
experiment = ExperimentContent(
    id="baseline", revision=1, design=claimed_reference, source_design=design,
    parameters=(
        ParameterAssignment(parameter="alpha", quantity=Quantity(value=10, unit="molecule/s")),
        ParameterAssignment(parameter="beta", quantity=Quantity(value=0, unit="1/s")),
    ),
    initial_counts=(InitialCount(species="x", quantity=Quantity(value=0.5, unit="molecule")),),
    observables=(Observable(id="amount_x", target=target),),
    interventions=(),
)
content_json = experiment.to_json()
```

All IDs, revisions, quantities and collections are explicit. Only fixed `kind`
and `schema_version` tokens have defaults. Collections require tuples of exact
native value types; lists, mappings and subclasses are rejected as nested values.
These strict boundaries are deliberate M0 reproducibility constraints.
`Quantity` accepts built-in `int`/`float` only, excluding booleans, nonfinite values
and integers outside `[-(2^53-1), 2^53-1]`. Quantities are nonnegative; compartment
volume must be positive. Exact units are `L`, `molecule`, `molecule/s`, `1/s`,
with role checks and no implicit conversion. Zero rates, fractional expected
counts, signed zero, positive subnormals and empty observables are accepted.

`source_design` is required validation context, neither stored nor serialized.
The reference ID/revision must match it; digest syntax is checked, but **digest
correspondence and trusted revision identity remain unverified**. Rebuilding an
Experiment (including `dataclasses.replace`) requires supplying `source_design`
again. Frozen content does not establish an archive of immutable committed revisions.
The committed document API delivered in #19 verifies Design content digests and
exact ID/revision/digest correspondence before accepting committed Experiments.

Failures raise `BioIRValidationError(ValueError)` with `category`, `path` and a
readable message. Paths are JSON Pointers relative to the constructor that failed:
`Quantity(value=-1, unit="molecule")` reports `/value`; an unresolved function port
at Design construction reports `/functions/0/target/port`. Unknown keywords,
missing arguments and positional arguments retain Python's `TypeError`.
One primary diagnostic is returned; multiply invalid inputs have no universal
error precedence guarantee. Categories follow the applicable P01 reference names;
native nonfinite quantities use `NUMBER_RANGE` and oversized integers use
`INTEGER_RANGE`. Structural and role-local quantity violations use `SCHEMA`.

Raw JSON parsing, duplicate keys, malformed Unicode, token overflow/underflow,
canonical bytes/digests, envelopes and exact committed Design references are
handled by the committed document API delivered in [#19](https://github.com/DRAGGON-Lab/FENIX/issues/19). Python literals have already
lost raw-token information; e.g. an underflowed literal is indistinguishable from
zero at this boundary. These content constructors do not compile or execute
models; the FIR, compiler, execution and results APIs are documented below.
Wider BioIR support is outside M0. Accepted fractional counts do not establish
SSA eligibility.

## Development checks

```sh
uv sync --project packages/python --locked
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests -v
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_content -v
uv run --project packages/python --locked --offline ruff check packages/python/src/fenix/bioir packages/python/tests/test_bioir.py packages/python/tests_native_content
uv run --project packages/python --locked --offline ruff format --check packages/python/src/fenix/bioir packages/python/tests/test_bioir.py packages/python/tests_native_content
uv run --project packages/python --locked --offline mypy --config-file packages/python/pyproject.toml
```

Ruff targets Python 3.12 on the new code/tests. Strict mypy checks `fenix.bioir`
through the editable installation, with the shipped `py.typed` marker and no
blanket missing-import suppression. Configuration follows the
[official Ruff configuration](https://docs.astral.sh/ruff/configuration/) and
[mypy import guidance](https://mypy.readthedocs.io/en/stable/running_mypy.html).
Ruff, mypy and jsonschema are locked development tools; rfc8785 is a locked runtime dependency.

The separate native-content suite uses a test-only structural adapter and
`jsonschema` to check **29 content projections** from the approved 92-case P01
catalog. [Coverage](tests_native_content/coverage.json) lists all 63 deferred cases
and reasons. Detailed paths use the corresponding accepted rejection-suite
expectations, translating constructor locations and `/content` explicitly.
Metadata variants exercise content only. This is not full native 92-case
conformance, biological validation or implementation approval. Both original
catalogs and fixture bytes remain unchanged. The package tests run against an
editable install and a clean wheel without development dependencies in CI.

This evidence consists of approved fixed fixture projections and hand-authored
behavioral regressions. Systematic generated-input/property-based and metamorphic
validation has not been performed. It is tracked in
[#59](https://github.com/DRAGGON-Lab/FENIX/issues/59) following #19's raw parsing and committed identity delivery, without adding an acceptance blocker for #18 or selecting
a testing framework in this delivery.

## Committed documents and exact Design references

`DesignDocument`, `ExperimentDocument` and `Metadata` are frozen, slotted,
keyword-only values. They compute their read-only scientific digest and expose
strict JSON loading. The #18 content constructors remain uncommitted authoring.

```python
from dataclasses import replace
from fenix.bioir import DesignDocument, ExperimentDocument, Metadata

committed_design = DesignDocument(content=design, metadata=Metadata(name="Example"))
resolved_content = replace(experiment, design=committed_design.reference, source_design=design)
committed_experiment = ExperimentDocument(content=resolved_content, source_design=committed_design)
wire_json = committed_experiment.to_json()
loaded = ExperimentDocument.from_json(wire_json, designs=(committed_design,), expected_digest=committed_experiment.digest)
assert loaded.digest == committed_experiment.digest
```

`canonical_content_bytes()` returns direct RFC 8785 content bytes for SHA-256;
it excludes envelope digest and metadata and applies no FIR normalization.
`to_dict()` returns fresh envelope data; `to_json()` is ordinary JSON for transport.
These are distinct operations: a large valid floating token may canonicalize to
an integer spelling outside P01's input token bound. Canonical bytes are hash
material, not a promise of P01 readback. Ordinary envelope JSON round trips preserve
the scientific digest, including large integral floats, signed zero and subnormals.

`from_json(str | bytes, expected_digest=None, previous=None)` rejects malformed
UTF-8/JSON, duplicate decoded keys, invalid Unicode, numeric range/underflow,
missing/unknown fields and invalid content. Experiment loading requires an explicit
`designs` tuple of verified Design documents. Both envelope digests are checked,
and the exact Design ID/revision/digest must match; no network lookup, repair or
newer-revision substitution occurs. Errors use `BioIRValidationError` with
JSON Pointers relative to the input document, including `/content` where applicable.
Required and unknown native constructor arguments retain Python argument errors.

`previous` supplies the trusted predecessor for loading replacement content.
`replace_content(content)` checks against the current document's logical ID and
requires an explicitly higher revision when canonical content changes. Experiment
replacement can supply an explicit `source_design`, otherwise it uses the current
context. Old documents remain unchanged. `with_metadata(metadata)` returns a new
envelope with the same scientific identity; omitted metadata and an explicit empty
`Metadata()` object remain distinguishable. Snapshot/audit identities remain P07.

The document conformance suite exercises all 92 P01 cases and the 97 P01 cases
from the rejection catalog, with no claim for its 110 P03/FIR cases. Generic JSON
fixtures directly exercise private production parser/JCS helpers; envelope cases
use public loaders. The legacy root-only structural paths are coarsened only for
the original catalog comparison; detailed paths and supplied input identities
are checked separately. The 29-case content-only suite remains useful independently.

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_documents -v
```

### Guarantees and evidence limits

- **Digest validity is not provenance authentication.** Modified content with its
  correctly recomputed digest is self-consistent, but may differ from what a
  researcher authorized. The optional `expected_digest` permits comparison with
  a trusted external expectation; establishing that trust is the caller's
  responsibility. Signatures, archives and provenance auditing remain future work.
- **Revision integrity is predecessor-relative.** Checks against a supplied
  trusted `previous` document do not establish global revision history, prevent
  concurrent conflicting branches or guarantee storage of historical documents.
  Immutable in-memory values provide no persistence or authenticated archive.
- **Generated-input conformance remains outstanding.** Approved fixed cases and
  hand-authored regressions do not exhaust interactions between numeric parsing,
  canonicalization, revisions and references. Property-based and metamorphic
  investigation remains required future work under
  [#59](https://github.com/DRAGGON-Lab/FENIX/issues/59), without becoming a retroactive
  acceptance blocker for #19's bounded milestone.
- **Python serializer agreement is not fully independent.** Production and the
  Python reference both use `rfc8785`. Their serializer agreement alone is
  insufficient independent evidence. The
  [approved P01 expectations](../../conformance/bioir/README.md),
  [approved canonicalization vectors](../../conformance/canonicalization/README.md)
  and [executed Julia/Node comparisons and audits](../../docs/verification/ep02-python-documents.md#executed-outcomes)
  supply additional bounded evidence for this milestone, without establishing
  exhaustive serializer correctness or biological validity.

## M0 BioIR-to-FIR compiler

```python
from fenix.compiler import compile_experiment
from fenix.fir import FIRDocument, FIRModel, FIRValidationError

fir = compile_experiment(loaded)  # verified ExperimentDocument from above
assert fir.model.to_dict()["capabilities"] == {"ode": True, "ssa": False}
model_bytes = fir.model.canonical_model_bytes()
identity_bytes = fir.model.identity_bytes()
model_digest = fir.digest
standalone = FIRDocument.from_json(fir.to_json())
standalone.validate_sources(committed_design, loaded)
assert FIRModel.from_json(model_bytes).digest == model_digest
```

The compiler accepts an exact native `ExperimentDocument`, using its verified local
Design context. It binds the one species to FIR `x` and binds production/decay
function roles to `alpha`/`beta`, independently of source names and declaration
order. It emits precisely `alpha - beta*x`, the two reaction templates and signed
stoichiometry, resolved values/units, initial count, exact observable IDs, fixed
assumptions and `{ode: true, ssa: false}`. Empty observables stay empty. Volume
introduces no multiplier. Missing assignments fail BioIR validation; inputs are
never repaired or supplied with biological defaults. The compiler does not run a
solver or establish SSA eligibility; P04 execution is supplied separately by
`fenix.execution`. An ODE capability declaration does not assert numerical
solvability.

`FIRModel` and `FIRDocument` are immutable, with validated factory construction.
`from_json(str | bytes)` uses P03 binary64 parsing for every number token, including
large integer spellings; BioIR continues to use P01's safe-integer-token rule.
`from_dict` accepts explicit wire-shaped dictionaries, copies them into immutable
storage, and requires finite built-in floats for mathematical numeric fields
(including stoichiometry), excluding booleans and implicit int/Decimal conversions.
Compiler conversion of already validated BioIR quantities to binary64 is explicit.
All returned dictionaries are fresh. Malformed/unknown fields, duplicate IDs,
invalid roles/units/references/templates, reaction/equation disagreement and
unsupported capability declarations fail `FIRValidationError` with category and
FIR-envelope paths such as `/model/parameters/0/unit` or `/provenance/symbol_map`.
No general algebraic equivalence is inferred or executed.

`model.normalized()` returns an independently validated immutable model, sorting
only the six declaration collections specified by P03, using UTF-16 ordering.
Original declarations and expression operand order are preserved; normalization
is idempotent. `canonical_model_bytes()` is `JCS(N(model))`; `identity_bytes()` is
JCS of exactly `{domain: "fenix.fir", canonicalization_version: "0.1.0", model: N(model)}`.
The lowercase SHA-256 `digest` hashes identity bytes, not bare model bytes.
Canonical model bytes read back under P03 with identical bytes and identity.

Compiler envelopes include both source digests and complete state/parameter symbol
maps, plus compiler name/version. These records and optional observable display
labels are provenance and never enter FIR identity. Author metadata and execution
settings are not copied into the model. Observable IDs, initial values, rates,
units, assumptions and capabilities are semantic and do affect identity.
Standalone envelopes may omit provenance. To verify producer/source correspondence,
use `validate_sources(design, experiment)` or supply both `design=` and `experiment=`
to `FIRDocument.from_json`/`from_dict`; one context alone is rejected. A mathematical
model digest alone is not source agreement, provenance authentication, empirical
validation or proof that a solver exists.

The native FIR suite exercises all 207 approved rejection cases with categories,
paths and supplied-input identities, all 84 canonicalization catalog cases
(including 13 exact normalization/identity vectors), and accepted compiler/source
controls. These sets overlap; they do not establish exhaustive generated-input or
cross-language compiler parity. The Python reference shares rfc8785; approved fixed
bytes and independent Julia/Node evidence remain necessary. Original catalog rows,
including historical NOT_RUN statuses, remain unchanged; new native results are
recorded separately.

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_fir -v
```

### Compiler guarantees and evidence limits

- **Compiler correctness and solver correctness have separate gates.** #20 emits
  validated mathematics; it does not execute the ODE or compare library-produced
  trajectories against the analytical oracle. Existing production-decay oracle
  checks validate reference evidence. Numerical execution was delivered in
  [#21](https://github.com/DRAGGON-Lab/FENIX/issues/21) under P04, followed by the
  independent scientific gate in [#29](https://github.com/DRAGGON-Lab/FENIX/issues/29).
- **FIR identity describes the resolved mathematical model.** Matching FIR means
  matching the complete resolved M0 mathematical model and its named observable
  interface. It does not establish identical experimental biological behavior.
  P01 BioIR declaration order remains identity-significant; P03 sorts only FIR
  `states`, `parameters`, `reactions`, `observables`, `equations` and `assumptions`.
- **Fixed conformance remains bounded.** The fixed tests do not exhaust
  interactions among numeric boundaries, declaration permutations and source
  mappings. Generated-input and metamorphic investigation remains outstanding
  under [#59](https://github.com/DRAGGON-Lab/FENIX/issues/59), with #20 as the
  prerequisite for its FIR/compiler portion. This follow-up does not retroactively
  block #20's bounded milestone or select a testing framework or dependency.

## M0 ODE execution

The ratified [P04 contract](../../spec/execution/proposals/ADR-P04.md) governs
`fenix.execution`. SciPy and NumPy are standard runtime dependencies; Julia is
not required. Execution accepts a validated `FIRModel`, including standalone
models. Compiler source verification remains separate.

```python
from fenix.execution import ODEExecutionSpec, solve_ode

settings = ODEExecutionSpec(
    time_grid=(0.0, 1.0, 10.0), method="DOP853",
    rtol=1e-10, atol=1e-12, max_step=1.0, max_nfev=100000,
)
trajectory = solve_ode(fir.model, settings)
assert trajectory.fir_digest == fir.digest
# Sample-major rows; columns align with state_ids and observable_ids.
counts = trajectory.state_values
```

Methods are exactly `DOP853` and `Radau`; Radau uses the analytical constant M0
Jacobian. Settings are explicit, frozen and keyword-only. Times must be a nonempty
tuple of finite nonnegative built-in floats in strictly increasing order; -0 and
+0 together are duplicates. Initial conditions apply at zero even if the first
requested sample is later. A zero-only grid returns the initial state after all
configuration/capability checks, without calling SciPy. Numerical settings require
positive finite built-in floats, `rtol >= 100*2**-52`, and a positive non-boolean
integer `max_nfev`. The budget counts RHS calls, not elapsed time or memory.
No numerical defaults, arbitrary solver kwargs, callback execution, method
switching or analytical fallback are exposed.

`ODETrajectory` is frozen with tuple-backed times, sample-major states and named
observables, units, settings, FIR digest, evaluation counts and NumPy/SciPy
versions. Empty observables have an empty row for every requested time. Backend
initial step selection is explicitly `None` (automatic). This standalone
in-memory output remains separate from the source-linked P07 capture API below.

**Numerical agreement is bounded; trajectories are not promised byte-identical.**
DOP853 showed small process-to-process bit differences even on the same host.
Local `rtol`/`atol` control estimates, not certified global error. The native tests
compare the approved 40-sample oracle at P04's absolute/relative acceptance bound
for both methods and two settings. This bounded corpus does not certify arbitrary
finite inputs, biological validity or the independent dual-language #29 gate.

**Every negative sampled count fails, however small.** The PI consciously accepted
that interpolation can cause rejection of a mathematically well-posed simulation.
There is no clipping. Ordinary binary64 underflow, including rounding to zero,
is allowed without a floor. Overflow, nonfinite output and failed/incomplete
integration fail explicitly; no successful partial trajectory is returned.

Invalid settings raise `ExecutionValidationError(ValueError)` with `category` and
field-relative `path`. Unsupported profiles use `FIRValidationError` with
`UNSUPPORTED_PROFILE` at `/profile`. Runtime `ODEExecutionError(RuntimeError)`
contains `category`, the frozen `spec` and actual `nfev`; categories distinguish
`WORK_LIMIT`, `NONFINITE`, `NEGATIVE_STATE`, `SOLVER_FAILURE` and `INVALID_OUTPUT`.
Programming errors are not caught by a blanket exception handler. The FIR's
mathematics, provenance, canonical bytes and digest remain unchanged by execution.

## Source-linked results and run manifests

The ratified [P07 contract](../../spec/results/proposals/ADR-P07.md) governs
`fenix.results`. [#22](https://github.com/DRAGGON-Lab/FENIX/issues/22) was closed
following PI-directed implementation review. PR #65 is merged on main at
`32acf4f4b51e257c7efed65203360e5e9ee83598`, with seven successful post-merge CI
jobs. Julia now implements its independently tested native M0 path. The
PI-accepted cross-language FIR and ODE gates merged through PRs #73/#74.
Alpha-profile/release acceptance remains separate; see the
[alpha candidate](../../docs/verification/m0-alpha/README.md).

```python
from fenix.results import RunRecord, run_experiment

record = run_experiment(experiment_document, settings)
manifest_json = record.manifest.to_json()
result_bytes = record.result_bytes

loaded = RunRecord.from_json(
    manifest_json, result_bytes, experiment=experiment_document,
    # Optional: expected_manifest_sha256=independently_trusted_sha256,
)
counts = loaded.result.state_values
```

Capture revalidates the exact committed Design and Experiment, compiles and
executes a normalized FIR copy, and records actual diagnostics, explicit solver
options, installed package/backend versions and UTC/monotonic timing. Failed
execution propagates the existing compiler/execution exception without a success
record. Zero-only grids skip integration after validation. `solve_ode` retains
its existing behavior and public trajectory type.

`RunRecord`, `RunManifest` and `ODEResult` are immutable validated values; use
capture or `RunRecord.from_json` to construct them. Typed result attributes use
tuples, including sample-major `state_values`/`observable_values`, named columns,
mapped `observable_state_ids`, units and times. Columns follow P03 normalized FIR
order. `manifest.to_dict()` and `result.to_dict()` return fresh dictionaries.
Callers own storage; no archives or filesystem helpers are provided.

Readback verifies strict JSON, field-specific numeric tokens, exact result-byte
SHA-256, full source references, recompiled FIR identity, settings, dimensions,
ordering, units and bitwise grid/observable correspondence. It never executes
the solver or replaces recorded environment observations. Original manifest text
and result bytes are retained, including formatting and final newlines. Use
`manifest.to_json()` for transport: signed-zero/subnormal binary64 values and
exact integer budgets/counters are preserved, including integers beyond Python's
decimal-string conversion limit. Generic JSON encoders may impose their own
integer limits.

`ResultValidationError(ValueError)` exposes `category` and a JSON Pointer `path`
prefixed with `/manifest` or `/result`. Invalid source context also rejects on
readback; capture preserves existing compiler and execution exceptions.

**Checksums establish consistency against supplied expectations.** A trusted
external manifest checksum detects alteration against that expectation. Without
it, plausible modified positive-time samples with recomputed checksums can pass.
Readback does not establish solver execution, numerical correctness, authorship
or biological validity. Repeatability remains bounded numerical agreement.
Capture records `producer.build_id = null` because this package has no reliable
embedded build identifier; readback preserves non-null recorded IDs. Build-ID
generation and broader provenance (#42) retain separate gates. Julia results
and the PI-accepted independent ODE evidence (#29) are now integrated; see the
[alpha candidate](../../docs/verification/m0-alpha/README.md) for remaining release gates.

## Experiment plots and summaries

Install `fenix-bio[plot]` for the Matplotlib figures. Use a successful
`assay.last_run.analyze()` snapshot, or pass a verified M0, P08 or P10 ODE
`RunRecord` to `fenix.analysis.ExperimentAnalysis.from_record(record)`.

```python
analysis = assay.last_run.analyze()
summary = analysis.summarize()
time_series = analysis.plot_time_series()
ranges = analysis.plot_summary()
# Supply the observation IDs used by your Experiment.
phase = analysis.plot_phase("observe_p1", "observe_p2")
time_series.savefig("experiment.png", dpi=160)
```

`window(start_s=..., stop_s=...)` selects an inclusive range on the existing
sample grid. The summary returns initial and final values and the earliest
sampled time for each extremum. Time-series and range plots put distinct units
and count bases on their own axes. The phase plot labels each axis separately.
Each view retains the Experiment ID, revision and digest and the FIR digest.
`summarize()` works without Matplotlib.
[Matplotlib's explicit figure API](https://matplotlib.org/stable/users/explain/figure/api_interfaces.html)

## Bounded M1 community API

`fenix.community` implements the [PI-accepted P08 executable profile](../../docs/verification/m1-executable-acceptance.md).
It has a separate namespace and schema/template dispatch from M0. Each Design
and Experiment is immutable and content-verified; returned dictionaries are fresh
copies. Author explicitly with `Design.from_content(content)` and
`Experiment.from_content(content, design=design)`, using the closed accepted
0.2.0 JSON shapes. `replace_content` checks logical identity and increasing
revision against the current document. Raw readers verify supplied digests,
strict numeric tokens, Unicode, bindings and exact local Design correspondence.
There is no network resolver, migration or callback serialization.

```python
from pathlib import Path
from fenix.community import Design, Experiment, compile_experiment, run_experiment, RunRecord
from fenix.execution import ODEExecutionSpec

packet = Path("spec/community/wire-candidates/two-strain-transient")
design = Design.from_json((packet / "design.json").read_bytes())
experiment = Experiment.from_json((packet / "experiment.json").read_bytes(), design=design)
fir = compile_experiment(experiment)
settings = ODEExecutionSpec(time_grid=(0.0, 1.0, 4.0), method="Radau",
                           rtol=1e-9, atol=1e-11, max_step=1.0, max_nfev=200000)
record = run_experiment(experiment, settings, build_id="example-build")
verified = RunRecord.from_json(record.result_bytes, record.manifest_bytes,
                              experiment=experiment)
assert verified.result.to_dict()["fir_digest"] == fir.digest
```

The example inputs are repository references; the installed library itself loads
only its packaged finite contracts and native dependencies. It does not import
reference tools or require the repository, Julia, jsonschema, or development
packages. Schema title/status labels retain their reviewed historical bytes;
the acceptance record supplies the later scientific decision.

`FIR.from_json(raw, experiment=experiment)` verifies every source value and map
before mathematical normalization. `model_bytes()`, `identity_bytes()` and
`digest` implement the accepted 0.2.0 domain wrapper and three sortable collections.
Provenance remains outside identity and must agree with the supplied immutable
sources. Only the finite exchange/Hill template is supported.

`solve_ode(fir, settings)` uses DOP853 or Radau without clipping, fallback or
analytical substitution. The canonical state order is `env.signal,
receiver.reporter, receiver.signal, sender.signal`, with explicit per-cell/total
scope metadata in captured results. Radau uses the full state-dependent exact
Jacobian. Undefined/nonfinite arithmetic, negative sensing stages, exhausted work
budgets, incomplete output and negative returned counts fail explicitly through
`ODEExecutionError`. Valid mathematics can fail at internal sensing stages.
Zero-only grids validate and skip integration. This API promises bounded
numerical agreement within the accepted profile, not universal success or replay.

Capture compiles once and solves once. Readback recompiles without solving,
checks original result bytes/checksum, exact sources/identity, state and observable
columns/scopes, grids (including signed zero), integer-form counters and backend
options. `expected_manifest_sha256` can supply an externally trusted checksum.
Python and Julia wire profiles can be read without executing either backend;
this package produces Python/SciPy runs only. Observed runtime/build fields are
opaque on readback. Consistency checks do not authenticate execution or establish
accuracy or biological validity. M1 native implementation review and independent
Julia/integration gates remain separate from contract/reference acceptance.

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_community -v
uv run --project packages/python --locked --offline ruff check packages/python/src/fenix/community packages/python/tests_native_community
uv run --project packages/python --locked --offline ruff format --check packages/python/src/fenix/community packages/python/tests_native_community
uv run --project packages/python --locked --offline mypy --config-file packages/python/pyproject.toml
```

## Native P10 oscillators

`fenix.oscillators` supports the ratified deterministic P10 single-cell and
three-strain templates. The API uses separate immutable Design and Experiment
snapshots. The Experiment contains the Design's exact local ID, revision and
digest. Write source declarations in the shape of the
[accepted examples](../../spec/oscillators/examples/README.md) and author them
with `Design.from_content` and `Experiment.from_content`. Both types accept
`from_json` for verified transport, an optional `previous` snapshot for revision
checks, and `expected_digest` for trusted content integrity. `to_bytes()` retains
source transport. `canonical_content_bytes()` gives the JCS scientific content.

```python
from fenix.oscillators import (
    Design, Experiment, ODEExecutionSpec, RunRecord, compile_experiment,
    run_experiment, solve_ode,
)

# design_content and experiment_content are the respective content objects.
design = Design.from_content(design_content)
experiment_content["design"] = design.reference
experiment = Experiment.from_content(experiment_content, design=design)
fir = compile_experiment(experiment)
spec = ODEExecutionSpec(
    method="Radau", time_grid=(0.0, 5.0, 10.0),
    rtol=1e-8, atol=1e-9, max_step=5.0, max_nfev=2_000_000,
)
trajectory = solve_ode(fir, spec)

# Capture performs its own single compile and solve.
captured = run_experiment(experiment, spec)
readback = RunRecord.from_json(
    captured.result_bytes, captured.manifest_bytes, experiment=experiment,
)
```

Use `FIR.from_json(raw)` to validate mathematical FIR. Pass `experiment=experiment`
to verify the complete producer map and exact resolved source values as well.
`model_bytes()` and `identity_bytes()` return normalized JCS bytes. Provenance
and solver settings stay outside the FIR digest. The solver returns only the
requested times in canonical FIR state order. Both methods begin integration at
time zero, including grids whose first requested point is positive.

`RunRecord.from_json` recompiles from the exact local sources without solving. It
preserves the original result and manifest bytes and validates the sample grid,
identities, scope and observable columns, counters and checksums. Pass a trusted
`expected_manifest_sha256` when available. The standalone
`ODEResult.from_json(raw, fir=fir)` and `RunManifest.from_json(raw)` factories
validate individual artifacts. Source-verified readback and independent
numerical comparisons establish different properties. See the
[P10 decision record](../../docs/verification/p10-ratification.md).

Run the two authoring-through-readback examples from the repository root.
The default grid spans 80,000 seconds at five-second intervals. Each output
directory contains the committed sources, compiled `fir.json`, verified
trajectory CSV and result JSON, and the manifest with execution settings and
source provenance. Select the accepted low-gain control for either template
or the broken-communication control for the three-strain template. Use
`--method Radau` to select the stiff solver or `--end-seconds 10` for a short run.

```sh
uv run --project packages/python --locked --offline python packages/python/examples/oscillators/single_cell.py /tmp/fenix-single
uv run --project packages/python --locked --offline python packages/python/examples/oscillators/three_strain.py /tmp/fenix-three
uv run --project packages/python --locked --offline python packages/python/examples/oscillators/single_cell.py /tmp/fenix-single-low --control low-gain
uv run --project packages/python --locked --offline python packages/python/examples/oscillators/three_strain.py /tmp/fenix-three-low --control low-gain
uv run --project packages/python --locked --offline python packages/python/examples/oscillators/three_strain.py /tmp/fenix-three-broken --control broken-communication
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_oscillators -v
```

The [P10 integration packet](../../docs/verification/p10-native-integration.md)
links the reproducible installed gate, representative figures, and numerical
evidence for the bounded models.

### Restricted direct SSA (P05)

Use `fenix.ssa.Design` and `Experiment` to commit P05 content mappings, or
`read_design` and `read_experiment` to verify committed JSON. Compile with
`compile_experiment` and use `read_fir` to verify standalone mathematics or
check a linked FIR against its two source documents. A standalone read checks
any declared provenance structurally. Supply both sources to verify producer
correspondence. Both P05 capability
variants execute through `solve_ssa(fir, SSAExecutionSpec(...))`.

`run_experiment` captures exact manifest and result bytes. The
`run_experiment_json` entry point also captures validation failures.
`read_run_record` binds existing bytes to the verified sources, FIR and
execution settings. `read_preflight_record` verifies failure records against
the supplied JSON inputs. See the repository's P05 ADR and accepted reference
packet for the supported reactions, schedules, count bounds and stream policy.
P05 ODE execution requires a separate backend profile.

From the repository root, with the locked Python environment:

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s packages/python/tests_native_ssa -v
uv run --project packages/python --locked --offline python packages/python/tests_native_ssa/study.py /tmp/fenix-python-p05-study "$(git rev-parse HEAD)"
```

Run a registered case from the repository root with the locked environment:

```sh
uv run --project packages/python --locked --offline python -I packages/python/examples/p05/ssa_example.py run addition /tmp/fenix-python-p05-addition
uv run --project packages/python --locked --offline python -I packages/python/examples/p05/ssa_example.py read /tmp/fenix-python-p05-addition
```

Use `birth`, `death`, `immigration-death`, `conversion`, `addition`,
`absorption`, or `competing-conversion`. The example writes the original
Design, Experiment, verified FIR, execution settings, manifest and result,
and a tidy `observations.csv`. The defaults are 32 replicates per stochastic
case and one zero-budget absorption replicate. See the
[P05 capability and replay evidence](../../docs/verification/p05-beta/README.md)
for the installed conformance matrix.

### P05 DOP853 bridge

The `fenix.ssa.ode` API provides a separate installed profile for a
verified dual-capability P05 FIR 0.4.0. Supply its original Design, Experiment
and FIR to `run_p05_ode(design, experiment, fir, spec)`. Construct the frozen
`P05ODEExecutionSpec` with explicit `observation_times`, `rtol`, `atol`,
`max_step` and `max_nfev`, or use `read_p05_ode_execution_spec` for portable
settings. Pass the same verified inputs and original record bytes to
`read_p05_ode_run_record` for checked byte-preserving readback.

The [ratification record](../../docs/verification/p05-python-ode-ratification.md)
links the bounded contract and reference packet. The installed Python P05
workflow runs the bridge against that packet and checks the shared positive-
horizon FIR and producer build fingerprint. The
[#112 acceptance receipt](https://github.com/DRAGGON-Lab/FENIX/issues/112#issuecomment-7287993013)
records landed verification.

```sh
uv run --project packages/python --locked --offline python -I packages/python/examples/p05/dual_example.py birth /tmp/fenix-python-p05-dual
```

The demo also accepts `immigration-death` and `competing-conversion`. Each
case exports raw inputs and both profile records with a first-moment CSV.
