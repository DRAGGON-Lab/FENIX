include("export.jl")

if abspath(PROGRAM_FILE) == @__FILE__
    export_case_cli(:single_cell, ARGS)
end
