# P06 package and wire compatibility ratification

On 2026-12-01 the PI replied “I ratify P06” after being asked to ratify
[ADR-P06](../../spec/compatibility/proposals/ADR-P06.md) and its candidate
matrix at commit `473ad951267ace6c429e34f65bbe1718aeade2a7`, tree
`6764cd41e1878c1ea4e24a127e20be4eea0efca4`. The reviewed ADR SHA-256 is
`f4e180687afaa4e7b878feb42903622b5b68b68308435303f16309bf5157ce38`.
The reviewed candidate matrix SHA-256 is
`d5b73156e774176d1f5168031e8ee116b52797c523d4d694abfd54b914fe5b14`.

The decision accepts independent Python and Julia package versions, the
initial `1.0.0` candidates, the separate wire versions and the bounded matrix,
including its directional readback rules. The
[active matrix](../../spec/compatibility/compatibility-matrix.json) records
ratified status. The approved execution rows retain their reviewed contents.

The optional archive contract and integrated stable release decision have
separate gates in #42 and #44. Distribution checks and the supported-profile
scientific evidence are required at the release candidate revision.
