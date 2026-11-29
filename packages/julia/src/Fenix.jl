module Fenix
include("BioIR.jl")
include("FIR.jl")
include("Compiler.jl")
include("Execution.jl")
include("Results.jl")
include("Community.jl")
include("Oscillators.jl")
export BioIR, FIR, Execution, Results, Community, Oscillators, compile_experiment
end # module Fenix
