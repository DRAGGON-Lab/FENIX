"""Native P10 deterministic single-cell and three-strain oscillator profiles."""
module Oscillators

using SHA
import JSON, SciMLBase, OrdinaryDiffEqTsit5, OrdinaryDiffEqRosenbrock
import ..BioIR, ..Community, ..Execution, ..Results
import ..Execution: ODEExecutionSpec
using LinearAlgebra: SingularException

export Design, Experiment, FIR, ODEResult, RunManifest, RunRecord, ValidationError,
       ODEExecutionSpec, SciMLExecutionSpec, from_content, replace_content, from_json, to_dict, to_json,
       digest, reference, normalized_model, model_bytes, identity_bytes, compile_experiment,
       solve_ode, run_experiment, result_bytes, manifest_bytes

include("oscillators/wire.jl")
include("oscillators/documents.jl")
include("oscillators/fir.jl")
include("oscillators/execution.jl")
include("oscillators/results.jl")

end
