"""Native P05 stochastic simulation in one well-mixed compartment."""
module SSA

using SHA: sha256
import ..BioIR, ..Results

export Design, Experiment, FIR, SSAExecutionSpec, SSAResult, SSARunRecord, SSAError,
       read_design, read_experiment, compile_experiment, read_fir, read_execution_spec,
       solve_ssa, run_experiment, run_experiment_json, read_run_record, read_preflight_record,
       content, reference, digest, identity_bytes, to_dict, to_json, manifest_bytes, result_bytes

include("ssa/wire.jl")
include("ssa/model.jl")
include("ssa/execution.jl")
include("ssa/records.jl")

end
