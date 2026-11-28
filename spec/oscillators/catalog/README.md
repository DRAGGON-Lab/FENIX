# Proposed P10 literal wire catalog

The [index](catalog.json) covers the 19 areas in the [wire review matrix](../wire-review-plan.md).
The input path is relative to this directory and the SHA-256 identifies the
raw file, including malformed UTF-8, escaped duplicate members and numeric
token spellings. Entries name companions, source documents or predecessors
where relevant. A root JSON Pointer is the empty string. The catalog records proposed native expectations and identifies the two
installed legacy witnesses by runtime and profile.

The `proposed-p10-rejection-evidence` CI artifact covers all 39 rejection
witnesses. Each entry gives the checker, observed outcome, and any emitted
category or schema keyword and verified instance pointer. Null fields indicate
unobserved values. Native diagnostic proposals remain pending. The independent
P01 reader verifies exact category and pointer pairs for raw-input witnesses.
Draft 7 branch errors report the schema's actual locations. For example,
the Boolean-number witness produces `oneOf` at `/content/parameters`, a
broader location than the proposed P10 pointer. The strict-study controls
record failure conditions and study coordinates. Installed legacy observations
retain runtime, profile, category and path from the installed reader receipts.

The bounded checks execute structure, raw P01 decoding, population tokens,
binary64 result links, exact source correspondence, independent P09 samples,
and independent canonical identity. Future native validation covers the
remaining binding, replay and capture obligations after PI ratification. The
execution-control inputs describe study test cases and are never accepted as
serialized callbacks or executable content.

The scientific identity entries pin normalized model bytes, wrapped identity
bytes and SHA-256. Python RFC 8785 serialization and ECMAScript sorting and
number serialization independently read the literal FIR documents. Both
compare the exact bytes with the stored artifacts. Permuting the six declared
collections is an identity-preserving case. A standalone-valid model with a
changed parameter value remains structurally valid when supplied with the old
producer record, then fails exact correspondence to the original source pair.

Both rehashed sample controls retain consistent observable copies and a valid
result-byte checksum in a companion illustration. The independent reference
comparison rejects the changed samples.

```sh
uv run --project packages/python --locked --offline python -m unittest discover -s spec/oscillators -p test_wire_catalog.py -v
node spec/oscillators/identity_audit.cjs --catalog
uv run --project conformance/oscillators --locked --offline python -m unittest discover -s conformance/oscillators/p10 -v
```
