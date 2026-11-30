# Verify P05 artifacts with the installed Julia public APIs.
const OUTPUT = ARGS[2]
const ARCHIVE = ARGS[3]
include(joinpath(ARCHIVE, "packages", "julia", "test_native_ssa", "support.jl"))
const PEER = "python-direct-ssa/0.1.0"

hashbytes(raw) = bytes2hex(sha256(raw))
grid_bits(grid) = [string(reinterpret(UInt64, Float64(t)); base=16, pad=16) for t in grid]

function installation_receipt()
    source = realpath(pathof(Fenix))
    @assert source == realpath(joinpath(ARCHIVE, "packages/julia/src/Fenix.jl"))
    files = ("execution.jl", "model.jl", "records.jl", "wire.jl")
    loaded = [read(joinpath(dirname(source), "ssa", name)) for name in files]
    build = hashbytes(reduce(vcat, loaded))
    backend = Dict(
        "profile" => SSA.PROFILE,
        "engine_build" => "Fenix/$(Base.pkgversion(Fenix)) sha256:$build",
        "numerical_environment" => "Julia $(VERSION) $(Sys.KERNEL)/$(Sys.ARCH); OpenLibm; nearest-even, gradual underflow, no reassociation",
        "rng" => "philox4x32-10", "rng_version" => "fenix-native/0.1.0",
        "stream_policy" => "fenix.p05.philox4x32-10.v1",
    )
    write(joinpath(OUTPUT, "julia-installation.json"), JSON.json(Dict(
        "path" => source, "files" => Dict(zip(files, hashbytes.(loaded))), "backend" => backend,
    )))
end

function reject(call, expected)
    try
        call()
    catch error
        error isa SSA.SSAError || rethrow()
        @assert error.category == expected (expected, error.category, error)
        return error.category
    end
    error("expected $expected rejection")
end

function identity_checks()
    design, experiment = case_sources(last(registered_cases()))
    fir = SSA.compile_experiment(design, experiment)
    d = SSA.content(design)
    foreach(key -> reverse!(d[key]), ("states", "parameters", "reactions"))
    reordered = SSA.Design(d)
    e = SSA.content(experiment)
    e["design"] = SSA.reference(reordered)
    foreach(key -> reverse!(e[key]), ("initial_counts", "parameters", "observables"))
    reordered_exp = SSA.Experiment(e, reordered)
    reordered_fir = SSA.compile_experiment(reordered, reordered_exp)
    @assert SSA.reference(reordered) != SSA.reference(design)
    @assert SSA.reference(reordered_exp) != SSA.reference(experiment)
    @assert SSA.identity_bytes(reordered_fir) == SSA.identity_bytes(fir)
    @assert SSA.digest(reordered_fir) == SSA.digest(fir)
    @assert SSA.to_dict(reordered_fir)["provenance"] != SSA.to_dict(fir)["provenance"]
    revised = SSA.Experiment(merge(SSA.content(experiment), Dict("revision" => 2)), design)
    reject(() -> SSA.read_fir(SSA.to_json(fir); design, experiment=revised), "source-identity")

    e = SSA.content(experiment)
    e["parameters"][1]["value"] = 0.5
    changed = SSA.compile_experiment(design, SSA.Experiment(e, design))
    @assert SSA.digest(changed) != SSA.digest(fir)
    @assert SSA.identity_bytes(changed) != SSA.identity_bytes(fir)
    wrong = merge(SSA.to_dict(changed), Dict("provenance" => SSA.to_dict(fir)["provenance"]))
    @assert SSA.digest(SSA.read_fir(JSON.json(wrong))) == SSA.digest(changed)
    reject(() -> SSA.read_fir(JSON.json(wrong); design, experiment), "source-identity")
    wrong["model"]["reactions"][1]["updates"][1]["delta"] = 1
    reject(() -> SSA.read_fir(JSON.json(wrong)), "source-identity")

    baseline = SSA.SSAExecutionSpec([0.0], 1, 0, "0"^32)
    reference = JSON.parse(SSA.run_experiment(design, experiment, baseline).manifest)
    settings = [
        ("grid", SSA.SSAExecutionSpec([0., 1.], 1, 0, "0"^32)),
        ("replicate-count", SSA.SSAExecutionSpec([0.], 2, 0, "0"^32)),
        ("budget", SSA.SSAExecutionSpec([0.], 1, 99, "0"^32)),
        ("seed", SSA.SSAExecutionSpec([0.], 1, 0, "1"^32)),
        ("profile", SSA.SSAExecutionSpec([0.], 1, 0, "0"^32; profile=PEER)),
    ]
    for (name, spec) in settings
        record = if name == "profile"
            reject(() -> SSA.run_experiment(design, experiment, spec), "capability")
            failed = SSA.run_experiment_json(SSA.to_json(design), SSA.to_json(experiment), SSA.to_json(spec))
            @assert JSON.parse(failed.manifest)["category"] == "capability"
            failed
        else
            SSA.run_experiment(design, experiment, spec)
        end
        @assert JSON.parse(record.manifest)["fir_digest"] == reference["fir_digest"] == SSA.digest(fir)
    end
    Dict(
        "design" => SSA.reference(design), "reordered_design" => SSA.reference(reordered),
        "experiment" => SSA.reference(experiment), "reordered_experiment" => SSA.reference(reordered_exp),
        "fir" => SSA.digest(fir), "reordered_fir" => SSA.digest(reordered_fir), "changed_fir" => SSA.digest(changed),
        "settings" => first.(settings),
        "rejections" => ["stale-revision", "wrong-producer", "malformed-FIR", "foreign-execution"],
    )
end

function special(name, profile)
    cases = Dict(case["id"] => case for case in registered_cases())
    if name == "execution-failure"
        case = cases["birth"]
        case["channels"][1]["rate"] = 1
        spec = SSA.SSAExecutionSpec([0, 1], 2, 1, "0"^30 * "dc"; profile)
    elseif name == "signed-grid"
        case = cases["absorption"]
        spec = SSA.SSAExecutionSpec([-0.0], 1, typemax(UInt64), "0"^32; profile)
    elseif name == "multi-state"
        case = cases["competing-conversion"]
        spec = SSA.SSAExecutionSpec([0], 1, 0, "0"^32; profile)
    elseif name == "transport"
        case = cases["absorption"]
        spec = SSA.SSAExecutionSpec([0, 1, 3], 3, 0, "0"^32; profile)
    else
        case = cases["birth"]
        spec = case_execution(case, profile)
    end
    case_sources(case)..., spec
end

const SPECIALS = ("transport", "multi-state", "signed-grid", "execution-failure", "malformed", "stale-source")
is_preflight(name) = name in ("malformed", "stale-source")

function produce_controls()
    folder = joinpath(OUTPUT, "transport", "julia")
    mkpath(folder)
    write(joinpath(OUTPUT, "julia-identity.json"), JSON.json(identity_checks()))
    for name in SPECIALS
        design, experiment, spec = special(name, SSA.PROFILE)
        record = if is_preflight(name)
            d, e = SSA.to_json(design), SSA.to_json(experiment)
            if name == "malformed"
                d = "{ \"kind\": \"Design\", "
            else
                revised = SSA.Design(merge(SSA.content(design), Dict("revision" => 2)))
                d = SSA.to_json(revised)
            end
            settings = SSA.to_json(spec)
            for (field, value) in (("design_raw", d), ("experiment_raw", e), ("execution_raw", settings))
                write(joinpath(folder, "$name.$field"), value)
            end
            SSA.run_experiment_json(d, e, settings)
        else
            SSA.run_experiment(design, experiment, spec)
        end
        write(joinpath(folder, "$name.manifest.json"), record.manifest)
        record.result === nothing || write(joinpath(folder, "$name.result.json"), record.result)
    end
end

function read_record(folder, name, design, experiment, spec; preflight=false, exported=false)
    fir = SSA.compile_experiment(design, experiment)
    if exported
        supplied_design = SSA.read_design(read(joinpath(folder, "$name.design.json")))
        supplied_exp = SSA.read_experiment(read(joinpath(folder, "$name.experiment.json")), supplied_design)
        @assert SSA.reference(supplied_design) == SSA.reference(design)
        @assert SSA.reference(supplied_exp) == SSA.reference(experiment)
        supplied = SSA.read_fir(read(joinpath(folder, "$name.fir.json")); design, experiment)
        @assert SSA.digest(supplied) == SSA.digest(fir)
        @assert SSA.identity_bytes(fir) == read(joinpath(folder, "$name.fir.jcs"))
        raw_spec = SSA.read_execution_spec(read(joinpath(folder, "$name.execution.json")))
        @assert SSA.to_dict(raw_spec) == SSA.to_dict(spec)
        @assert grid_bits(raw_spec.observation_times) == grid_bits(spec.observation_times)
    end
    raw = read(joinpath(folder, "$name.manifest.json"))
    path = joinpath(folder, "$name.result.json")
    payload = isfile(path) ? read(path) : nothing
    checked = if preflight
        SSA.read_preflight_record(raw;
            design_raw=read(joinpath(folder, "$name.design_raw")),
            experiment_raw=read(joinpath(folder, "$name.experiment_raw")),
            execution_raw=read(joinpath(folder, "$name.execution_raw")))
    else
        SSA.read_run_record(raw, payload; design, experiment, fir, spec)
    end
    m = JSON.parse(checked.manifest)
    if preflight
        @assert m["execution"] == SSA.to_dict(spec)
    end
    @assert SSA.manifest_bytes(checked) == raw
    @assert SSA.result_bytes(checked) == payload
    producer = first(split(spec.profile, '-'))
    installation = JSON.parsefile(joinpath(OUTPUT, "$producer-installation.json"))
    @assert m["backend"] == installation["backend"]
    m, Dict(
        "id" => name, "producer" => producer, "reader" => "julia",
        "route" => preflight ? "read_preflight_record" : "read_run_record",
        "manifest_sha256" => hashbytes(raw), "result_sha256" => payload === nothing ? nothing : hashbytes(payload),
        "status" => m["status"], "grid_bits" => grid_bits(spec.observation_times),
    )
end

function read_all()
    receipts = []
    try
        for producer in ("python", "julia")
            profile = "$producer-direct-ssa/0.1.0"
            cases = registered_cases()
            for case in cases
                name = case["id"]
                design, experiment = case_sources(case)
                m, row = read_record(joinpath(OUTPUT, producer), name, design, experiment,
                                     case_execution(case, profile); exported=true)
                @assert m["status"] == "success"
                push!(receipts, row)
            end
            case = last(cases)
            design, experiment = case_sources(case)
            m, row = read_record(joinpath(OUTPUT, "allocation", producer), case["id"],
                                 design, experiment, case_execution(case, profile))
            @assert m["status"] == "success"
            push!(receipts, merge(row, Dict("id" => "balanced-allocation")))
            for name in SPECIALS
                preflight = is_preflight(name)
                m, row = read_record(joinpath(OUTPUT, "transport", producer), name,
                                     special(name, profile)...; preflight)
                if name == "execution-failure"
                    @assert m["phase"] == "execution" && m["category"] == "resource-exhaustion"
                    @assert m["completed_replicates"] == m["failed_replicate"] == m["applied_events"] == 1
                    @assert 0 < m["last_clock"] < 1 && row["result_sha256"] === nothing
                elseif preflight
                    @assert m["category"] == (name == "malformed" ? "input" : "source-identity")
                else
                    @assert m["status"] == "success"
                end
                push!(receipts, row)
            end
        end
        for item in JSON.parsefile(joinpath(OUTPUT, "mutations", "index.json"))
            folder = joinpath(OUTPUT, "mutations", item["producer"], item["id"])
            profile = item["producer"] * "-direct-ssa/0.1.0"
            design, experiment, spec = special(item["base"], profile)
            fir = SSA.compile_experiment(design, experiment)
            raw = read(joinpath(folder, "manifest.json"))
            path = joinpath(folder, "result.json")
            payload = isfile(path) ? read(path) : nothing
            read_mutation() = SSA.read_run_record(raw, payload; design, experiment, fir, spec)
            observed = if item["layer"] == "installation provenance"
                record = read_mutation()
                installation = JSON.parsefile(joinpath(OUTPUT, "$(item["producer"])-installation.json"))
                @assert JSON.parse(record.manifest)["backend"] != installation["backend"]
                "provenance"
            else
                reject(read_mutation, item["expected"])
            end
            push!(receipts, merge(item, Dict("reader" => "julia", "route" => "read_run_record", "observed" => observed)))
        end
    finally
        write(joinpath(OUTPUT, "julia-readback.json"), JSON.json(receipts))
    end
end

Dict("receipt" => installation_receipt, "controls" => produce_controls, "read" => read_all)[ARGS[1]]()
