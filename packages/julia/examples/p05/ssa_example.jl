using Fenix, JSON, SHA

const SSA = Fenix.SSA
const FIXTURES = normpath(joinpath(@__DIR__, "..", "..", "..", "..", "conformance", "ssa"))
catalog(name) = JSON.parsefile(joinpath(FIXTURES, name))
registered_cases() = [catalog("cases.json")["cases"]; catalog("competition.json")]

function case_sources(case)
    initial = case["initial"]
    states = sort!(collect(keys(initial)))
    design = SSA.Design(Dict(
        "kind" => "Design", "schema_version" => "0.4.0", "id" => "model", "revision" => 1,
        "compartment" => Dict("volume" => 1, "unit" => "L"),
        "states" => [Dict("id" => state, "unit" => "molecule") for state in states],
        "capabilities" => Dict("ode" => false, "ssa" => true),
        "parameters" => [Dict("id" => "k$(i-1)", "unit" => channel["from"] === nothing ? "events/s" : "1/s")
                         for (i, channel) in pairs(case["channels"])],
        "reactions" => [Dict("id" => "r$(i-1)", "microscopic_rate" => "k$(i-1)",
            "reactants" => channel["from"] === nothing ? [] : [Dict("state" => channel["from"], "count" => 1)],
            "products" => channel["to"] === nothing ? [] : [Dict("state" => channel["to"], "count" => 1)])
            for (i, channel) in pairs(case["channels"])]))
    intervention = get(case, "addition", nothing)
    schedule = intervention === nothing ? [] : [Dict("time" => intervention["time"],
        "additions" => [Dict("state" => "x", "count" => intervention["count"])])]
    experiment = SSA.Experiment(Dict(
        "kind" => "Experiment", "schema_version" => "0.4.0", "id" => "trial", "revision" => 1,
        "design" => SSA.reference(design), "initial_counts" => [Dict("state" => s, "count" => initial[s]) for s in states],
        "parameters" => [Dict("id" => "k$(i-1)", "value" => c["rate"]) for (i, c) in pairs(case["channels"])],
        "observables" => [Dict("id" => s, "state" => s) for s in states], "interventions" => schedule), design)
    design, experiment
end

function case_execution(case, profile=SSA.PROFILE; replicates=32)
    seed = bytes2hex(sha256("fenix.p05.conformance.seed.v1\0" * case["id"])[1:16])
    absorption = case["id"] == "absorption"
    SSA.SSAExecutionSpec(case["observation_times"], absorption ? 1 : replicates,
                         absorption ? 0 : 10000, seed; profile)
end

function budget_failure(profile=SSA.PROFILE)
    birth = only(filter(case -> case["id"] == "birth", registered_cases()))
    birth["channels"][1]["rate"] = 1
    spec = SSA.SSAExecutionSpec([0, 1], 2, 1, "0"^30 * "dc"; profile)
    case_sources(birth)..., spec
end

function write_observations(path, result)
    open(path, "w") do io
        println(io, "replicate_id,time_s,quantity,id,molecules")
        for row in result["replicates"], (i, time) in pairs(result["observation_times"])
            for (kind, ids, values) in (
                ("state", result["state_ids"], row["counts"][i]),
                ("observable", result["observable_ids"], row["observables"][i]),
            ), (name, value) in zip(ids, values)
                println(io, join((row["id"], time, kind, name, value), ","))
            end
        end
    end
end

function read_example(folder)
    design = SSA.read_design(read(joinpath(folder, "design.json")))
    experiment = SSA.read_experiment(read(joinpath(folder, "experiment.json")), design)
    manifest = read(joinpath(folder, "manifest.json"), String)
    fir = SSA.read_fir(read(joinpath(folder, "fir.json")); design, experiment,
                       expected_digest=JSON.parse(manifest)["fir_digest"])
    @assert SSA.identity_bytes(fir) == read(joinpath(folder, "fir.jcs"))
    spec = SSA.read_execution_spec(read(joinpath(folder, "execution.json")))
    path = joinpath(folder, "result.json")
    payload = isfile(path) ? read(path, String) : nothing
    record = SSA.read_run_record(manifest, payload; design, experiment, fir, spec)
    @assert (record.manifest, record.result) == (manifest, payload)
    record
end

function run_example(name, folder, replicates)
    design, experiment, spec = if name == "execution-failure"
        budget_failure()
    else
        case = only(filter(case -> case["id"] == name, registered_cases()))
        case_sources(case)..., case_execution(case; replicates)
    end
    fir = SSA.compile_experiment(design, experiment)
    mkdir(folder)
    design_raw, experiment_raw, fir_raw, settings = SSA.to_json.((design, experiment, fir, spec))
    for (file, raw) in (("design.json", design_raw), ("experiment.json", experiment_raw),
                        ("fir.json", fir_raw), ("fir.jcs", SSA.identity_bytes(fir)),
                        ("execution.json", settings))
        write(joinpath(folder, file), raw)
    end
    record = SSA.run_experiment_json(design_raw, experiment_raw, settings; fir_raw)
    write(joinpath(folder, "manifest.json"), record.manifest)
    record.result === nothing || write(joinpath(folder, "result.json"), record.result)
    verified = read_example(folder)
    if name == "execution-failure"
        @assert verified.result === nothing
        @assert JSON.parse(verified.manifest)["category"] == "resource-exhaustion"
    else
        write_observations(joinpath(folder, "observations.csv"), JSON.parse(verified.result))
    end
end

function case_names()
    [getindex.(registered_cases(), "id"); "execution-failure"]
end

if abspath(PROGRAM_FILE) == @__FILE__
    if length(ARGS) == 2 && first(ARGS) == "read"
        folder = ARGS[2]
        folders = isfile(joinpath(folder, "manifest.json")) ? [folder] : joinpath.(folder, case_names())
        for path in folders
            record = read_example(path)
            println(JSON.json(Dict(
                "case" => basename(path), "status" => "PASS",
                "manifest_sha256" => bytes2hex(sha256(record.manifest)),
                "result_sha256" => record.result === nothing ? nothing : bytes2hex(sha256(record.result)),
            )))
        end
    elseif length(ARGS) in (3, 4) && first(ARGS) == "run"
        _, name, folder = ARGS[1:3]
        replicates = length(ARGS) == 4 ? parse(Int, ARGS[4]) : 32
        if name == "all"
            mkdir(folder)
            for case in case_names()
                run_example(case, joinpath(folder, case), replicates)
            end
        else
            run_example(name, folder, replicates)
        end
    else
        error("usage: ssa_example.jl run CASE NEW_OUTPUT [REPLICATES] or read RECORD_DIRECTORY")
    end
end
