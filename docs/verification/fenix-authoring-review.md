# FENIX authoring and Experiment review

The review followed the Python notebook path through authoring, committed
Design and Experiment documents, FIR compilation, ODE results, and export.
It also checked the package and specification boundaries for the Julia
implementation, the community and oscillator profiles, and the existing SSA
result path. The changes are in Python's authoring, export, and presentation
layers. [Architecture](../../ARCHITECTURE.md) · [Approved decisions](../approved-decisions.md)

## Network diagrams

Graphviz already lays out directed interactions and groups components by
strain. The genomic view already provides a strain drill-down. The gap was the
mapping between authored molecule semantics and the displayed symbols. The
updated Graphviz view can embed SBOL Visual 3.0 glyphs as part of the generated
SVG. Molecular glyphs follow the published type associations. Sequence glyphs
for promoters, coding sequences, and terminators follow explicit ontology
roles. The genome view shows a backbone for an explicitly ordered layout.
Variable identifiers remain visible as text. The released glyph files are
vendored for offline use.
[Graphviz image attributes](https://graphviz.org/docs/attrs/image/)
· [SBOL Visual 3.0](https://sbolstandard.org/visual-specification/version-3.0.0/)
· [Glyph origin and license](../../packages/python/src/fenix/authoring/glyphs/README.md)

## Experiment results

The native result records already verify the source and metadata. The
notebooks repeated column extraction and plotting, which made it easy for
observation plots to drift from the committed Experiment. The reusable analysis
reads verified ODE records for M0, P08 and P10. It keeps the recorded sample
grid, distinguishes count bases, and retains the Experiment and FIR
identities. It provides time-series, sampled range, and two-observable
projection figures through Matplotlib's Figure API. It also reports endpoints
and extrema. A future SSA view needs explicit replicate and sampling
conventions appropriate to that result contract. Julia continues to own its
native results and conformance checks.
[Python usage](../../packages/python/README.md#experiment-plots-and-summaries)
· [Matplotlib Figure API](https://matplotlib.org/stable/users/explain/figure/api_interfaces.html)

## SBOL3 export

The existing exporter preserves participant URIs and resolves community
transport through ComponentReferences. The exporter now preserves supplied
ontology roles on local molecular definitions. External component references
continue to link directly to their definitions. The supported formats are
RDF/XML, Turtle, and sorted N-Triples. The destination is atomically replaced
after validation and serialization. Tests compare the round-tripped RDF and
check destination preservation on a failed export. Layout placement comes
from authored orders. Kinetics and simulation assumptions remain with the
source FENIX artifacts.
[SBOL 3.1 data model](https://sbolstandard.org/datamodel-specification/version-3.1.0/)
· [pySBOL3 validation](https://pysbol3.readthedocs.io/en/latest/validation.html)

## Engineering follow-ups

- `Assay.run()` compiles a FIR before calling the native capture API, which
  compiles the Experiment internally. Any optimization should preserve the
  diagnostics associated with preflight, exact source readback, and atomic
  publication of a successful snapshot.
- Stable owned SBOL identities currently rely on pySBOL3 1.2's child naming
  behavior. The exporter retains the version bound and should recheck
  full-URI round trips when updating pySBOL3. External component role
  overrides are a separate interchange case.

## Local verification

- PASS. Repository harness, Ruff lint and formatting, strict mypy, the Python
  package and native suites, and the Julia package tests.
- PASS. Native FIR and ODE parity and the installed native M1 comparison
  against the accepted references. The retained M1 audit verified all 307
  packet fingerprints.
- PASS. Installed Python wheel rendering with bundled glyphs and only the
  core runtime dependencies. Chrome verified strain navigation and embedded
  glyphs in all four notebook views.
- PASS. Fresh notebook kernels produced 9 single-cell and 12 community
  figures and completed their SBOL exports.
- P10 coverage for this review uses the native Python suite and the two
  notebook runs against the existing source witnesses.
