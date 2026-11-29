include("export.jl")

if abspath(PROGRAM_FILE) == @__FILE__
    export_case_cli(:three_strain, ARGS)
end
