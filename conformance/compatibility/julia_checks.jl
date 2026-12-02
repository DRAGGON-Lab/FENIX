# Run P06 production and readback checks with the installed source archive.
using Fenix, JSON, UUIDs
include(joinpath(@__DIR__, "..", "..", "examples", "m0", "production_decay.jl"))
include(joinpath(@__DIR__, "..", "..", "packages", "julia", "examples", "p05", "ssa_example.jl"))

const ROOT = normpath(joinpath(@__DIR__, "..", ".."))
const MATRIX = JSON.parsefile(joinpath(ROOT, "spec", "compatibility", "compatibility-matrix.json"))
const COMPATIBILITY_FIXTURES = Dict(
    "m1" => (Fenix.Community, "community/wire-candidates/two-strain-transient"),
    "p10-single-cell" => (Fenix.Oscillators, "oscillators/examples/single-cell"),
    "p10-three-strain" => (Fenix.Oscillators, "oscillators/examples/three-strain"),
)
raw(folder, name) = read(joinpath(folder, name * ".json"), String)

function changed(input, path, value="999.0.0")
    data = JSON.parse(input)
    target = data
    for key in path[1:end-1]
        target = target[key]
    end
    @assert target[path[end]] != value
    target[path[end]] = value
    JSON.json(data)
end

function reject(check, error_type, categories)
    try
        check()
    catch failure
        failure isa error_type || rethrow()
        @assert failure.category in categories sprint(showerror, failure)
        return
    end
    error("An unsupported input was accepted")
end

function produce(row, method, out)
    family = row["family"]
    if family == "m0"
        case = "baseline-five"
        experiment = M0Example.build_experiment(case)
        spec = M0Example.execution_settings(case, method)
        unsupported = Fenix.Execution.ODEExecutionSpec(;
            time_grid=spec.time_grid, method, rtol=spec.rtol, atol=spec.atol,
            max_step=spec.max_step, max_nfev=spec.max_nfev, profile="ssa")
        reject(Fenix.FIR.FIRValidationError, ("UNSUPPORTED_PROFILE",)) do
            Fenix.Execution.solve_ode(Fenix.compile_experiment(experiment).model, unsupported)
        end
        M0Example.save_run(experiment, spec, out)
    elseif family == "p05-direct-ssa"
        run_example("immigration-death", out, 2)
    else
        api, relative = COMPATIBILITY_FIXTURES[family]
        fixture = joinpath(ROOT, "spec", relative)
        design, experiment = raw(fixture, "design"), raw(fixture, "experiment")
        source = api.from_json(api.Experiment, experiment; design=api.from_json(api.Design, design))
        fir = api.compile_experiment(source)
        spec = api.ODEExecutionSpec(; time_grid=(0.0, 1.0), method, rtol=1e-10,
                                    atol=1e-12, max_step=1.0, max_nfev=100_000)
        unsupported = api.ODEExecutionSpec(; time_grid=spec.time_grid, method,
            rtol=spec.rtol, atol=spec.atol, max_step=spec.max_step, max_nfev=spec.max_nfev, profile="ssa")
        reject(Fenix.Execution.ODEExecutionError, ("UNSUPPORTED_PROFILE",)) do
            api.solve_ode(fir, unsupported)
        end
        record = api.run_experiment(source, spec)
        mkdir(out)
        for (name, data) in (("design", design), ("experiment", experiment),
                             ("fir", api.to_json(fir)), ("manifest", api.manifest_bytes(record)),
                             ("result", api.result_bytes(record)))
            write(joinpath(out, name * ".json"), data)
        end
    end
end

function verify(row, folder)
    family = row["family"]
    wire = MATRIX["wire_sets"][MATRIX["families"][family]["wire_set"]]
    design, experiment, fir, manifest, result =
        (raw(folder, name) for name in ("design", "experiment", "fir", "manifest", "result"))
    header = JSON.parse(manifest)
    profile_header = family == "p05-python-ode" ? "execution" : "backend"
    @assert header[profile_header]["profile"] == row["profile"]
    @assert header["schema_version"] == wire["manifest"]
    @assert JSON.parse(result)["schema_version"] == wire["result"]
    @assert JSON.parse(fir)["model"]["schema_version"] == wire["fir"]
    @assert JSON.parse(design)["content"]["schema_version"] == wire["design"]
    @assert JSON.parse(experiment)["content"]["schema_version"] == wire["experiment"]
    if startswith(family, "p05")
        settings = raw(folder, "execution")
        source_design = SSA.read_design(design)
        source = SSA.read_experiment(experiment, source_design)
        verified_fir = SSA.read_fir(fir; design=source_design, experiment=source)
        @assert JSON.parse(String(SSA.identity_bytes(verified_fir)))["canonicalization_version"] == wire["canonicalization"]
        if !("julia" in row["readers"])
            reject(() -> SSA.read_execution_spec(settings), SSA.SSAError, ("input", "capability"))
            @assert !isdefined(SSA, :run_p05_ode)
            spec = SSA.SSAExecutionSpec([0.0, 1.0], 1, 1, "0"^32)
            reject(SSA.SSAError, ("input", "capability")) do
                SSA.read_run_record(manifest, result; design=source_design,
                                    experiment=source, fir=verified_fir, spec)
            end
            return
        end
        record = read_example(folder)
        @assert record.manifest == manifest && record.result == result
        reject(() -> SSA.read_design(changed(design, ("content", "schema_version"))), SSA.SSAError, ("capability",))
        reject(() -> SSA.read_fir(changed(fir, ("model", "schema_version"))), SSA.SSAError, ("capability",))
        for key in ("schema_version", "profile")
            reject(() -> SSA.read_execution_spec(changed(settings, (key,))), SSA.SSAError, ("capability",))
        end
        spec = SSA.read_execution_spec(settings)
        for (path, categories) in ((("schema_version",), ("input", "capability")),
                                   (("backend", "profile"), ("capability",)))
            reject(SSA.SSAError, categories) do
                SSA.read_run_record(changed(manifest, path), result;
                                    design=source_design, experiment=source, fir=verified_fir, spec)
            end
        end
        changed_result = changed(result, ("schema_version",))
        reject(SSA.SSAError, ("input", "capability")) do
            SSA.read_run_record(changed(manifest, ("result_sha256",), bytes2hex(sha256(changed_result))),
                                changed_result; design=source_design, experiment=source, fir=verified_fir, spec)
        end
        return
    end

    @assert header["fir"]["canonicalization_version"] == wire["canonicalization"]
    if family == "m0"
        bio, model, records = Fenix.BioIR, Fenix.FIR, Fenix.Results
        source_design = bio.from_json(bio.DesignDocument, design)
        source = bio.from_json(bio.ExperimentDocument, experiment; designs=[source_design])
        model.from_json(model.FIRDocument, fir; design=source_design, experiment=source)
        reader = (m, r) -> records.from_json(records.RunRecord, m, Vector{UInt8}(codeunits(r)); experiment=source)
        record = reader(manifest, result)
        @assert record.result_bytes == Vector{UInt8}(codeunits(result))
        @assert records.to_json(record.manifest) == manifest
        reject(() -> bio.from_json(bio.DesignDocument, changed(design, ("content", "schema_version"))),
               bio.BioIRValidationError, ("SCHEMA",))
        reject(() -> model.from_json(model.FIRDocument, changed(fir, ("model", "schema_version"))),
               model.FIRValidationError, ("SCHEMA",))
        error_type = records.ResultValidationError
    else
        api, _ = COMPATIBILITY_FIXTURES[family]
        source = api.from_json(api.Experiment, experiment; design=api.from_json(api.Design, design))
        api.from_json(api.FIR, fir; experiment=source)
        reader = (m, r) -> api.from_json(api.RunRecord, r, m; experiment=source)
        record = reader(manifest, result)
        @assert api.manifest_bytes(record) == Vector{UInt8}(codeunits(manifest))
        @assert api.result_bytes(record) == Vector{UInt8}(codeunits(result))
        reject(() -> api.from_json(api.Design, changed(design, ("content", "schema_version"))),
               api.ValidationError, ("SCHEMA", "UNSUPPORTED_VERSION"))
        reject(() -> api.from_json(api.FIR, changed(fir, ("model", "schema_version")); experiment=source),
               api.ValidationError, ("SCHEMA", "UNSUPPORTED_VERSION"))
        error_type = api.ValidationError
    end
    for (path, categories) in ((("schema_version",), ("SCHEMA", "UNSUPPORTED_VERSION")),
                               (("backend", "profile"), ("SCHEMA", "UNSUPPORTED_PROFILE")),
                               (("fir", "canonicalization_version"), ("SCHEMA", "IDENTITY", "UNSUPPORTED_VERSION")))
        reject(() -> reader(changed(manifest, path), result), error_type, categories)
    end
    changed_result = changed(result, ("schema_version",))
    reject(error_type, ("SCHEMA", "UNSUPPORTED_VERSION")) do
        reader(changed(manifest, ("output", "sha256"), bytes2hex(sha256(changed_result))), changed_result)
    end
end

function main(args)
    mode, exchange, archive = args
    @assert mode in ("produce", "read")
    @assert MATRIX["status"] == "ratified"
    package = MATRIX["packages"]["julia"]
    @assert Base.pkgversion(Fenix) == VersionNumber(package["candidate_version"])
    @assert Base.PkgId(Fenix).uuid == UUID(package["uuid"])
    @assert string(nameof(Fenix)) == package["package"]
    @assert realpath(pathof(Fenix)) == realpath(joinpath(archive, "packages", "julia", "src", "Fenix.jl"))
    reject(Fenix.Execution.ExecutionValidationError, ("UNSUPPORTED_METHOD",)) do
        Fenix.Execution.ODEExecutionSpec(; time_grid=(0.0,), rtol=1e-10, atol=1e-12,
                                        max_step=1.0, max_nfev=1, method="unknown")
    end
    for row in MATRIX["execution"]
        mode == "produce" && row["producer"] != "julia" && continue
        for method in row["methods"]
            folder = joinpath(exchange, row["id"], method)
            if mode == "produce"
                mkpath(dirname(folder))
                produce(row, method, folder)
            end
            verify(row, folder)
            println("PASS ", mode, " ", row["id"], "/", method)
        end
    end
end

main(ARGS)
