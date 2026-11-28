# Exercise only public M0 and P08 reader entry points from an archived package.
using Fenix, JSON, SHA

const B = Fenix.BioIR
const F = Fenix.FIR
const R = Fenix.Results
const C = Fenix.Community
const SPEC = dirname(@__DIR__)

function fixtures(profile)
    if profile == "M0"
        sources = joinpath(SPEC, "bioir/proposals/examples")
        results = joinpath(SPEC, "results/proposals/julia-examples")
        return (
            joinpath(sources, "design.json"),
            joinpath(sources, "experiment.json"),
            joinpath(SPEC, "fir/proposals/examples/production-decay.json"),
            joinpath(SPEC, "results/proposals/examples/zero-only.result.json"),
            joinpath(results, "zero-only.manifest.json"),
        )
    end
    folder = joinpath(SPEC, "community/wire-candidates/threshold-n1")
    return map(name -> joinpath(folder, name), (
        "design.json", "experiment.json", "fir.json", "zero.result.json", "zero.julia.manifest.json",
    ))
end

function exercise(profile)
    design, experiment, fir, result, manifest = map(read, fixtures(profile))
    if profile == "M0"
        load_design = raw -> B.from_json(B.DesignDocument, raw)
        source = load_design(design)
        load_experiment = raw -> B.from_json(B.ExperimentDocument, raw; designs=(source,))
        scenario = load_experiment(experiment)
        load_fir = raw -> F.from_json(F.FIRDocument, raw; design=source, experiment=scenario)
        load_record = (res, man) -> R.from_json(R.RunRecord, man, res; experiment=scenario)
    else
        load_design = raw -> C.from_json(C.Design, raw)
        source = load_design(design)
        load_experiment = raw -> C.from_json(C.Experiment, raw; design=source)
        scenario = load_experiment(experiment)
        load_fir = raw -> C.from_json(C.FIR, raw; experiment=scenario)
        load_record = (res, man) -> C.from_json(C.RunRecord, res, man; experiment=scenario)
    end
    load_fir(fir)
    load_record(result, manifest)
    rejections = []
    for template in ("single-cell", "three-strain")
        directory = joinpath(@__DIR__, "examples", template)
        projected = read(joinpath(directory, "zero-grid.result.json"))
        companion = JSON.parse(String(copy(manifest)))
        companion["output"]["sha256"] = bytes2hex(sha256(projected))
        for (filename, reader, error_type) in (
            ("design.json", load_design, B.BioIRValidationError),
            ("experiment.json", load_experiment, B.BioIRValidationError),
            ("fir.json", load_fir, F.FIRValidationError),
            ("zero-grid.result.json", raw -> load_record(raw, JSON.json(companion)), R.ResultValidationError),
            ("zero-grid.python.manifest.json", raw -> load_record(result, raw), R.ResultValidationError),
            ("zero-grid.julia.manifest.json", raw -> load_record(result, raw), R.ResultValidationError),
        )
            expected = profile == "P08" ? C.ValidationError : error_type
            caught = try
                reader(read(joinpath(directory, filename)))
                nothing
            catch error
                error isa expected || rethrow()
                error
            end
            caught === nothing && error("$profile accepted $template/$filename")
            push!(rejections, Dict(
                "profile" => profile,
                "template" => template,
                "input" => filename,
                "diagnostic" => string(nameof(typeof(caught))),
                "category" => caught.category,
                "path" => caught.path,
            ))
        end
    end
    return rejections
end

function main(output)
    installed = realpath(pathof(Fenix))
    checkout = realpath(joinpath(SPEC, "../packages/julia/src/Fenix.jl"))
    installed != checkout || error("expected Fenix from an independently extracted archive")
    report = Dict("julia" => string(VERSION), "package" => installed,
                  "rejections" => vcat(exercise("M0"), exercise("P08")))
    open(output, "w") do stream
        JSON.print(stream, report, 2)
        println(stream)
    end
end

main(only(ARGS))
