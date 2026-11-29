include("export.jl")

if abspath(PROGRAM_FILE) == @__FILE__
    export_case(:three_strain, ARGS...)
end
