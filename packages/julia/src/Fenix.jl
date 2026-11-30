module Fenix
include("BioIR.jl")
include("FIR.jl")
include("Compiler.jl")
include("Execution.jl")
include("Results.jl")
include("Community.jl")
include("Oscillators.jl")
include("SSA.jl")
export BioIR, FIR, Execution, Results, Community, Oscillators, SSA, compile_experiment
end # module Fenix
