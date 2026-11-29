include("export.jl")

if abspath(PROGRAM_FILE) == @__FILE__
    export_case(:single_cell, ARGS...)
end
