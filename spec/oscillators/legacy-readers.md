# Installed native legacy-reader isolation

The standalone Python wheel and Julia archive each loaded valid M0 and P08
Design, Experiment, FIR and run-record fixtures first. Each then rejected the
two P10 Design, Experiment, FIR and result examples and both P10 manifest
profiles, for 24 typed errors per runtime. Each compound call used a valid
legacy companion. P10 result tests used a legacy manifest whose output checksum
was updated to match the exact supplied result bytes. The input under test was
left intact.

These were the observed diagnostics for both templates on CPython 3.12.16 and
Julia 1.10.13. An empty pointer identifies the root. These multiply incompatible
cross-version examples do not prescribe a cross-runtime error precedence.

| Reader | Input | Python diagnostic, category and pointer | Julia diagnostic, category and pointer |
|---|---|---|---|
| M0 | Design and Experiment | BioIRValidationError, SCHEMA, `/metadata/status` | BioIRValidationError, SCHEMA, `/metadata/status` |
| M0 | FIR | FIRValidationError, SCHEMA, `/canonicalization_version` | FIRValidationError, SCHEMA, `/canonicalization_version` |
| M0 | Result | ResultValidationError, SCHEMA, `/result/state_owners` | ResultValidationError, SCHEMA, `/result/state_scopes` |
| M0 | Both manifests | ResultValidationError, UNSUPPORTED_VERSION, `/manifest/schema_version` | ResultValidationError, UNSUPPORTED_VERSION, `/manifest/schema_version` |
| P08 | Design and Experiment | CommunityValidationError, SCHEMA, `/content` | ValidationError, SCHEMA, `/content` |
| P08 | FIR | CommunityValidationError, SCHEMA, empty | ValidationError, SCHEMA, `/provenance` |
| P08 | Result | CommunityValidationError, SCHEMA, `/schema_version` | ValidationError, SCHEMA, `/state_owners` |
| P08 | Both manifests | CommunityValidationError, SCHEMA, `/schema_version` | ValidationError, SCHEMA, `/fir/canonicalization_version` |

The [oscillator workflow](../../.github/workflows/repressilator-candidate.yml)
records the exact installation and readback commands, and uploads each observed
typed outcome. The [structural isolation tests](test_wire_dispatch.py) separately
exercise the proposed P10 and legacy schemas. P10 native execution is pending
PI ratification.
