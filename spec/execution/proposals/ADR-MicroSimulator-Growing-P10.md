# ADR proposal for growing P10 runs in MicroSimulator

**Status: PROPOSED.** The PI must approve the mapping and numerical criteria
before implementation. The existing fixed-volume P10 export approval applies
to its stationary single-cell CPU run.

## Scope

SimBOL would produce an inline native MicroSimulator Run and a provenance
receipt for each of the two bounded P10 walkthroughs. The growing spatial Run
uses the resolved P10 expression and exchange coefficients. It has separate
growth, geometry, population and numerical settings. In the notebook, the
FENIX Experiment remains a deterministic, fixed-volume and fixed-population
ODE. Its time series retain the accepted P09/P10 assumptions.

### Inputs and source verification

- A locally validated SBOL3 RDF/XML document provides topology. Resolve
  SubComponents, ComponentReferences, Interactions and Participations by full
  URI within their owning Component. Match each transport endpoint through
  `inChildOf` and `refersTo`. External SBOL component definitions are provenance
  references. Conversion uses local data and never fetches those definitions.
- A FENIX export supplies the committed Design, Experiment and FIR plus an
  explicit binding from the relevant SBOL feature and interaction URIs to
  owner, species and declaration IDs. The exact Design, Experiment and FIR
  source bytes and the SBOL bytes are bound with SHA-256. Read the native
  artifacts through the P10 readers, including shared Design identity and
  recompiled FIR correspondence. Validate the unit, basis and resolved scalar
  assignments and counts against the committed Experiment and FIR.
- Verify the whole bound topology against the Design, including the role and
  owner of every participating feature. For the single cell, match
  sensor → DNA inhibition and that DNA → transcript production to the
  same NOT gate. For the community, match sensor → transcript inhibition,
  template-free transcript production, translation, catalytic signal synthesis,
  pool losses and both directions of every exchange. DNA placement remains
  an SBOL annotation. Reject missing, duplicate, extra or unsupported
  mathematical bindings, unresolved endpoints, changed hashes and
  mismatched units before writing either output.
- A separate scenario supplies the settings below and references strains by
  their bound owner identities. It is explicit and versioned. The receipt
  records input hashes, committed document references, FIR digest, SBOL
  URI-to-native-name map, scenario hash, output Run hash and the tested
  FENIX, SimBOL and MicroSimulator revisions. Stage and validate the complete
  outputs before publishing them to a new destination.

## Proposed count and rate mapping

Use seconds and µm. Convert each committed cell volume in litres to µm³
by multiplying by `10^15`. Choose the founder radius
`r = cbrt(10^15 V / (6π))` and centerline length `l₀ = 4r`, then narrow the
dimensions to the engine's binary32 representation. The engine's bookkeeping
volume is `B = πr²(l + 2r)` using the realized dimensions. Divide founder
molecular counts by `B₀` to get molecules/µm³. Measure amounts at later times
using each cell's realized `B`; report the extracellular total separately in
molecules. Reject nonfinite inputs, normalization loss that maps a nonzero
value to zero, invalid geometry and quantities whose units or bases differ
from those declared by P10.

Use a fixed transcription capacity per cell. For an mRNA concentration
`c_m`, use `(b + h H(c_sensor / K_μm³)) / B - γ_m c_m`. Here
`H(z) = 1 / (1 + zⁿ)` takes a dimensionless concentration ratio. The Hill
threshold is `K_μm³ = K / 10^15`, and the exponent is dimensionless. Evaluate
both branches of the bounded-ratio expression safely since the native
`Select` may evaluate both. Use `β c_m - γ_p c_p` for protein and
`σ c_p - γ_a c_a` for intracellular signal synthesis and loss where both
are declared. The rate constants keep their resolved seconds-based units.
Sensing and catalysis preserve the sensor and catalyst pools.

An alternative is to scale transcription capacity with cell volume so the
concentration production term is constant. That changes the transcription
per cell as the cell grows. The proposed fixed-count capacity retains the
per-cell basis of the P10 assignments. The engine applies dilution once
from realized `B_old / B_new` before reaction rates. Equal division inherits
the parent's concentration in each daughter, conserving amount through the
sum of their volumes. This is fractional deterministic count accounting.

### Community exchange and medium loss

Per cell per signal, use `J_out = k_out B c_a` and
`J_in = k_in B C_sampled`, both in molecules/s. Use `J_out - J_in` for the
native signal exchange, and `(J_in - J_out) / B` for the paired intracellular
concentration rate. Here `C_sampled` is the engine's weighted sample of the
extracellular field in molecules/µm³. Scatter the signed flux with the same
weights. A live founder or descendant contributes its own flux. The P10
population multipliers belong to the fixed-population Experiment.

The initial concentration of each signal is its committed total divided by
the fluid lattice volume. The proposed chamber is closed, with zero flow,
no imposed concentrations and no excluded fluid voxels. Each site carries
a uniform first-order loss `-γ_e C` independent of cell biomass. It is
required even when there are zero cells. The total is
`Σ_sites C_site V_site`; the conserved transport-only inventory adds
`Σ_cells B c_a` across live cells.

### Native format prerequisite

At inspected MicroSimulator revision
`e296b18984439f41fba992e581d755dfd5af2ee7`, the engine supports uniform
loss via its affine grid reaction API. The native media fields expose
diffusion and boundary/initial levels, and the native strain
`degradation` rule deposits a biomass-weighted loss. That rule would make
the committed extracellular decay depend on the spatial colony.

The proposal requires a narrow native Model media field for a finite
nonnegative uniform first-order loss in reciprocal model time, default zero.
The native loader must apply it to fluid sites so the headless loader and the
desktop file picker run the same document. Review that field, validation and
native round trip with MicroSimulator maintainers before enabling the
community handoff. A Python-only reaction applied after loading would leave
the desktop execution without the loss. A boundary sink or a biomass sink
would instead change the spatial model.

## Proposed bounded scenarios

Both examples use a shallow XY chamber with reflective mechanical walls at
`x = ±12.5`, `y = ±25`, and `z = ±0.4` µm. Each founder starts at `z = 0`
with axis `+x`. The single-cell founder starts at `(0, 0, 0)`. The three
community strains in declared scenario order start at `(-4, -2, 0)`,
`(4, -2, 0)` and `(0, 4, 0)` µm. Use equal division at centerline length
`10r`, XY division jitter, a constant centerline growth rate of `1/128 s⁻¹`,
and native contact mechanics with unity growth-load scaling. The layer
restricts vertical stacking. This remains a three-dimensional mechanics
engine with a shallow confinement.

The community uses a 25 × 50 × 1 fluid lattice, origin
`(-12, -24.5, 0)` µm and spacing `(1, 1, 0.8)` µm, for a nominal
1,000 µm³ matching the committed `10⁻¹² L` medium. Use the lattice's
represented voxel volume for the initial conversion and verify the narrowing
error. Use uniform diffusion `D = 0.25 µm²/s` per signal and Forward Euler
transport with the no-flux stencil. The single-cell scenario has no
extracellular signal grid. Both use CPU, seed `42`, step `1/64 s`,
and a 16,000-step limit. The founder count is one for the single cell and
three for the community. Stop at four and twelve cells, respectively,
or the step limit, whichever comes first. These growth and spatial
parameters are illustrative.

## Proposed acceptance checks

1. Load both Runs in the native validator and CPU runner. At step zero,
   require exactly the stated founders with unique identities, exact strain
   mappings, and initial amounts matching the committed counts. Check
   binary32 narrowing against the represented dimensions and grid volumes.
2. Check every rate with an independently enumerated asymmetric state
   and a closed, zero-flow exchange control. Compare the first Euler
   update from the realized diluted state with the analytical expression.
   Use an absolute reconstructed-count tolerance
   `64u (|x₀| + Δt Σ|rate terms| + 1)`, `u = 2^-24`. Use an independent
   uniform-field decay witness through 64 steps, with zero founders,
   compared to `E₀(1 - Δt γ_e)^n` to relative error at most `10^-4`.
3. For growth and division without reactions, compare pre- and post-step
   inventory including all descendants. For transport without synthesis
   or decay, compare the paired weight deposition independently and require
   relative combined inventory drift at most `10^-3` through 256 steps,
   using a one-molecule floor. With synthesis and decay enabled, require
   the signed inventory ledger to close to `10^-3` relative error
   over the same window, scaled by initial inventory plus cumulative
   absolute sources and losses and floored at one molecule.
4. Step both complete scenarios through their declared stop, retaining
   finite nonnegative states. Require each founder lineage to divide and
   verify the daughter identities and nondecreasing live cell count. Repeat
   at `1/128 s` with a 32,000-step limit. Report differences in matched
   sampled count inventories and the first division time per lineage.
   Invariant thresholds apply to both resolutions. Candidate thresholds
   and settings require independent feasibility evidence before acceptance.
5. Reject altered SBOL participants, missing kinetics, stale FENIX bindings,
   mixed count bases and unsupported native media loss before writing a Run.
   Verify each Run in the installed desktop app through **Open a document**.
   Confirm it is paused at step zero, **Play** advances it, and both the
   app window close and the notebook's **Close viewer** close the correct
   instance after separate launches.

The PI decision should record the transcription capacity basis, inheritance,
geometry, exchange and stop settings, and the review owner of the native
medium loss field. Engineering review should record the exact tested viewer
and engine revision alongside the unchanged FENIX conformance results.

References

- [P09 count equations and balances](../../oscillators/ADR-P09.md)
- [P10 portable oscillator contract](../../oscillators/ADR-P10.md)
- [MicroSimulator model specification at the inspected revision](https://github.com/DRAGGON-Lab/MicroSimulator/blob/e296b18984439f41fba992e581d755dfd5af2ee7/spec/v1alpha1/model.md)
- [MicroSimulator growth and chemistry](https://github.com/DRAGGON-Lab/MicroSimulator/blob/e296b18984439f41fba992e581d755dfd5af2ee7/docs/engine/growth.md)
- [MicroSimulator transport and signals](https://github.com/DRAGGON-Lab/MicroSimulator/blob/e296b18984439f41fba992e581d755dfd5af2ee7/docs/engine/transport.md)
