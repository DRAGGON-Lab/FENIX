# Run the P10 public API from a separately installed Julia source archive.
using Fenix
using JSON
using SHA

const P10 = Fenix.Oscillators
const METHODS = Dict("python" => ("DOP853", "Radau"), "julia" => ("Tsit5", "Rodas5P"))

fingerprint(raw) = bytes2hex(sha256(raw))
fingerprint_file(path) = fingerprint(read(path))
load(path) = JSON.parsefile(path)
function write_report(path, object)
    ispath(path) && error("refusing to overwrite $path")
    open(path, "w") do io
        JSON.print(io, object, 2)
        println(io)
    end
end

function sources(contents)
    design = P10.from_content(P10.Design, contents["design"])
    content = deepcopy(contents["experiment"])
    content["design"] = P10.reference(design)
    design, P10.from_content(P10.Experiment, content; design)
end

function experiment_from(folder)
    design = P10.from_json(P10.Design, read(joinpath(folder, "design.json")))
    P10.from_json(P10.Experiment, read(joinpath(folder, "experiment.json")); design)
end

function settings(job, method; grid=Tuple(0.0:job["sample_step_s"]:job["end_s"]))
    P10.SciMLExecutionSpec(;
        time_grid=grid, method,
        rtol=job["rtol"], atol=job["atol"],
        max_step=job["max_step_s"], max_nfev=job["max_nfev"],
    )
end

function jacobians(plan, probes)
    map(sort!(collect(keys(probes)))) do name
        contents = probes[name]
        _, experiment = sources(contents)
        fir = P10.compile_experiment(experiment)
        model = P10.normalized_model(fir)
        ids = [state["id"] for state in model["states"]]
        initial = Float64[contents["initial"][id] for id in ids]
        spec = settings(first(plan["runs"]), "Rodas5P"; grid=(0.0, 0.01))
        matrix = fill(NaN, length(ids), length(ids))
        function instrumented_backend(problem, spec)
            problem.f.jac(matrix, initial, nothing, 0.0)
            derivative = fill(NaN, length(ids))
            problem.f.tgrad(derivative, initial, nothing, 0.0)
            all(iszero, derivative) || error("autonomous derivative is nonzero")
            P10._sciml_solve(problem, spec)
        end
        P10._solve_ode(fir, spec, instrumented_backend)
        Dict(
            "case" => name, "row_state_ids" => ids, "column_state_ids" => ids,
            "matrix" => [collect(row) for row in eachrow(matrix)],
        )
    end
end

function instrument(output, job, contents)
    _, experiment = sources(contents)
    calls = Dict("compile" => 0, "solve" => 0)
    function compile(experiment)
        calls["compile"] += 1
        P10.compile_experiment(experiment)
    end
    function solve(fir, spec)
        calls["solve"] += 1
        P10.solve_ode(fir, spec)
    end
    spec = settings(job, "Tsit5"; grid=(0.0, 0.01))
    P10._capture(experiment, spec; compile, solve)
    calls == Dict("compile" => 1, "solve" => 1) || error("capture call counts")
    write_report(joinpath(output, "julia-capture-counts.json"), calls)
end

function instrument_readback(output, record, experiment)
    compiles = Ref(0)
    function compile(experiment)
        compiles[] += 1
        P10.compile_experiment(experiment)
    end
    raw, manifest = P10.result_bytes(record), P10.manifest_bytes(record)
    reread = P10._read_record(raw, manifest; experiment, compile)
    compiles[] == 1 || error("readback did not compile once")
    raw == P10.result_bytes(reread) && manifest == P10.manifest_bytes(reread) ||
        error("instrumented readback changed bytes")
    write_report(joinpath(output, "julia-readback-counts.json"),
        Dict("compile" => compiles[], "solve" => 0))
end

function run(mode, output, revision)
    plan_path = joinpath(output, "inputs.json")
    source_path = joinpath(output, "source-contents.json")
    plan, contents = load(plan_path), load(source_path)
    runtime = mode == "produce" ? "julia" : "python"
    rows = []
    for job in plan["runs"], method in METHODS[runtime]
        case, setting = job["case"]["id"], job["setting"]
        folder = joinpath(output, case, setting, method)
        if mode == "produce"
            design, experiment = sources(contents["runs"][case])
            ispath(folder) && error("refusing to overwrite $folder")
            mkpath(folder)
            record = P10.run_experiment(experiment, settings(job, method))
            fir = P10.compile_experiment(experiment)
            for (name, raw) in (
                "design.json" => P10.to_json(design),
                "experiment.json" => P10.to_json(experiment),
                "model.jcs" => P10.model_bytes(fir),
                "identity.jcs" => P10.identity_bytes(fir),
                "result.json" => P10.result_bytes(record),
                "manifest.json" => P10.manifest_bytes(record),
            )
                write(joinpath(folder, name), raw)
            end
        else
            experiment = experiment_from(folder)
            result, manifest = (read(joinpath(folder, "$name.json")) for name in ("result", "manifest"))
            record = P10.from_json(P10.RunRecord, result, manifest; experiment)
            P10.result_bytes(record) == result && P10.manifest_bytes(record) == manifest ||
                error("transport bytes changed")
            isempty(rows) && instrument_readback(output, record, experiment)
            fir = P10.compile_experiment(experiment)
            P10.model_bytes(fir) == read(joinpath(folder, "model.jcs")) || error("peer model bytes differ")
            P10.identity_bytes(fir) == read(joinpath(folder, "identity.jcs")) || error("peer identity bytes differ")
        end
        push!(rows, Dict(
            "case" => case, "setting" => setting, "method" => method, "status" => "PASS",
            "result_sha256" => fingerprint(P10.result_bytes(record)),
            "manifest_sha256" => fingerprint(P10.manifest_bytes(record)),
            "fir_digest" => P10.digest(fir),
            "design_sha256" => fingerprint_file(joinpath(folder, "design.json")),
            "experiment_sha256" => fingerprint_file(joinpath(folder, "experiment.json")),
            "model_sha256" => fingerprint_file(joinpath(folder, "model.jcs")),
        ))
    end
    report = Dict{String,Any}(
        "runtime" => "julia", "mode" => mode, "source_revision" => revision,
        "input_sha256" => fingerprint_file(plan_path),
        "source_contents_sha256" => fingerprint_file(source_path),
        "package" => pathof(Fenix), "runs" => rows,
    )
    if mode == "produce"
        report["jacobians"] = jacobians(plan, contents["probes"])
        first_job = first(plan["runs"])
        instrument(output, first_job, contents["runs"][first_job["case"]["id"]])
    end
    write_report(joinpath(output, "julia-$mode.json"), report)
end

function catalog_entry(row, catalog)
    raw = read(joinpath(catalog, row["input"]))
    companion = Dict(key => joinpath(catalog, path) for (key, path) in row["companions"])
    operation = row["operation"]
    load_design(path) = P10.from_json(P10.Design, read(path))
    function pair()
        design = load_design(companion["design"])
        P10.from_json(P10.Experiment, read(companion["experiment"]); design)
    end

    if operation == "legacy"
        Fenix.Community.from_json(Fenix.Community.Design, raw)
    elseif operation == "design"
        previous = haskey(companion, "predecessor") ? load_design(companion["predecessor"]) : nothing
        value = P10.from_json(P10.Design, raw; previous)
        codeunits(P10.to_json(value)) == raw || error("source bytes changed")
    elseif operation == "experiment"
        design = load_design(companion["design"])
        previous = if haskey(companion, "predecessor")
            original = load_design(joinpath(catalog, "../examples/single-cell/design.json"))
            P10.from_json(P10.Experiment, read(companion["predecessor"]); design=original)
        else
            nothing
        end
        value = P10.from_json(P10.Experiment, raw; design, previous)
        codeunits(P10.to_json(value)) == raw || error("source bytes changed")
    elseif operation == "fir"
        experiment = haskey(companion, "experiment") ? pair() : nothing
        fir = P10.from_json(P10.FIR, raw; experiment)
        if haskey(row, "identity")
            expected = row["identity"]
            P10.model_bytes(fir) == read(joinpath(catalog, expected["model"])) || error("literal model bytes differ")
            P10.identity_bytes(fir) == read(joinpath(catalog, expected["identity"])) || error("literal identity bytes differ")
            P10.digest(fir) == expected["digest"] || error("literal FIR digest differs")
        end
        if row["id"] == "standalone-rebound"
            P10.model_bytes(fir) != read(joinpath(catalog, "expected/three-strain.model.jcs")) ||
                error("changed parameter did not change model bytes")
            P10.identity_bytes(fir) != read(joinpath(catalog, "expected/three-strain.identity.jcs")) ||
                error("changed parameter did not change identity bytes")
        end
    elseif operation == "ode-result"
        fir = P10.from_json(P10.FIR, read(companion["fir"]))
        P10.from_json(P10.ODEResult, raw; fir)
    elseif operation == "run-manifest"
        result = read(companion["result"])
        record = P10.from_json(P10.RunRecord, result, raw; experiment=pair())
        P10.result_bytes(record) == result && P10.manifest_bytes(record) == raw ||
            error("literal transport changed")
    else
        error("unknown catalog operation $operation")
    end
end

function audit_catalog(output, catalog)
    results = map(filter(load(joinpath(output, "catalog-routes.json"))) do row
        operation = row["operation"]
        operation ∉ ("study", "independent_reference") &&
            !(operation == "legacy" && row["runtime"] != "Julia")
    end) do row
        observed = try
            catalog_entry(row, catalog)
            ("accept", nothing, nothing)
        catch failure
            failure isa Union{P10.ValidationError,Fenix.Community.ValidationError} || rethrow()
            ("reject", failure.category, failure.path)
        end
        expected = row["expected"]
        target = (expected["outcome"], expected["category"], expected["pointer"])
        observed == target || error("$(row["id"]): observed $observed; expected $target")
        Dict("id" => row["id"], "outcome" => observed[1], "category" => observed[2], "pointer" => observed[3])
    end
    write_report(joinpath(output, "julia-catalog.json"), results)
end

function capture_budgets(output)
    contents = load(joinpath(output, "source-contents.json"))
    design, experiment = sources(contents["runs"]["single-cell"])
    fir = P10.compile_experiment(experiment)
    for method in METHODS["julia"], budget in (137, big(2)^53 + 1)
        spec = P10.SciMLExecutionSpec(time_grid=(0.0, 5.0, 10.0), method=method,
            rtol=1e-8, atol=1e-9, max_step=5.0, max_nfev=50_000, maxiters=budget)
        record = P10.run_experiment(experiment, spec)
        result, manifest = P10.result_bytes(record), P10.manifest_bytes(record)
        verified = P10.from_json(P10.RunRecord, result, manifest; experiment)
        P10.to_dict(verified.manifest)["backend"]["solver"]["options"]["maxiters"] == budget ||
            error("configured budget differs from actual record")
        P10.result_bytes(verified) == result && P10.manifest_bytes(verified) == manifest ||
            error("budget readback changed transport")
        folder = joinpath(output, "budgets", "$method-$budget")
        mkpath(folder)
        for (name, raw) in (
            "design.json" => P10.to_json(design),
            "experiment.json" => P10.to_json(experiment),
            "fir.json" => P10.to_json(fir),
            "result.json" => result,
            "manifest.json" => manifest,
        )
            write(joinpath(folder, name), raw)
        end
    end
end

mode, output, revision, archive, catalog = ARGS
startswith(realpath(pathof(Fenix)), realpath(archive) * "/") ||
    error("P10 must load from the isolated Julia archive")
if mode == "read"
    # This read-only process must fail if source-verified readback enters the solver.
    P10.solve_ode(::P10.FIR, ::Union{P10.ODEExecutionSpec,P10.SciMLExecutionSpec}) = error("readback entered solve_ode")
end
if mode == "catalog"
    audit_catalog(output, catalog)
elseif mode == "budgets"
    capture_budgets(output)
elseif mode in ("produce", "read")
    run(mode, output, revision)
else
    error("unknown mode $mode")
end
