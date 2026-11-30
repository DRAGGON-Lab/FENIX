using Test
include("support.jl")

@testset "P05 sources and FIR identities" begin
    witness, design, experiment, fir = load_witness()
    @test SSA.digest(fir) == witness["manifest"]["fir_digest"]
    @test SSA.identity_bytes(fir) == read(joinpath(FIXTURES, "wire-example.jcs"))
    spec = SSA.read_execution_spec(JSON.json(witness["execution"]))
    payload = read(joinpath(FIXTURES, "wire-result.json"))
    original = JSON.json(witness["manifest"])
    checked = SSA.read_run_record(original, payload; design, experiment, fir, spec)
    @test SSA.manifest_bytes(checked) == codeunits(original)
    @test SSA.result_bytes(checked) == payload
    for fixture in catalog("ssa-only-identities.json")
        model = fixture["identity"]["model"]
        standalone = SSA.read_fir(JSON.json(Dict("model" => model, "provenance" => nothing)))
        @test SSA.digest(standalone) == fixture["sha256"]
        @test SSA.identity_bytes(standalone) == read(joinpath(FIXTURES, fixture["id"] * ".jcs"))
        d = SSA.content(design)
        d["capabilities"]["ode"] = false
        d = SSA.Design(d)
        e = SSA.content(experiment)
        e["design"] = SSA.reference(d)
        e["interventions"] = model["interventions"]
        e = SSA.Experiment(e, d)
        @test SSA.digest(SSA.compile_experiment(d, e)) == fixture["sha256"]
    end
    for token in ("-1", "true", "-0", "2.0", "2e0", "9007199254740992")
        raw = replace(JSON.json(witness["experiment"]), "\"count\":2" => "\"count\":" * token)
        @test_throws SSA.SSAError SSA.read_experiment(raw, design)
    end
    mutated = deepcopy(witness["fir"])
    mutated["provenance"]["experiment"]["digest"] = "0"^64
    @test_throws SSA.SSAError SSA.read_fir(JSON.json(mutated); design, experiment)
    mutated = deepcopy(witness["fir"])
    mutated["model"]["reactions"][1]["updates"][1]["delta"] = -1
    @test_throws SSA.SSAError SSA.read_fir(JSON.json(mutated); design, experiment)
    mutated = deepcopy(witness["fir"])
    mutated["model"]["reactions"][1]["deterministic_flux"] = nothing
    @test_throws SSA.SSAError SSA.read_fir(JSON.json(mutated); design, experiment)
end

@testset "P05 standalone linked FIR and verified producer correspondence" begin
    witness, design, experiment, fir = load_witness()
    raw = SSA.to_json(fir)
    for options in (NamedTuple(), (; expected_digest=SSA.digest(fir)), (; design, experiment))
        checked = SSA.read_fir(raw; options...)
        @test SSA.to_dict(checked)["provenance"] == SSA.to_dict(fir)["provenance"]
        @test SSA.identity_bytes(checked) == SSA.identity_bytes(fir)
        @test SSA.identity_bytes(checked) == read(joinpath(FIXTURES, "wire-example.jcs"))
    end
    @test_throws SSA.SSAError SSA.read_fir(raw; expected_digest="0"^64)
    @test_throws SSA.SSAError SSA.read_fir(raw; design)
    @test_throws SSA.SSAError SSA.read_fir(raw; experiment)
    value = JSON.parse(raw)
    value["provenance"]["experiment"]["digest"] = "invalid"
    @test_throws SSA.SSAError SSA.read_fir(JSON.json(value))
    value["provenance"]["experiment"]["digest"] = "0"^64
    stale = JSON.json(value)
    standalone = SSA.read_fir(stale; expected_digest=SSA.digest(fir))
    @test SSA.identity_bytes(standalone) == SSA.identity_bytes(fir)
    @test_throws SSA.SSAError SSA.read_fir(stale; design, experiment)
    revised = SSA.Experiment(merge(SSA.content(experiment), Dict("revision" => 2)), design)
    @test_throws SSA.SSAError SSA.read_fir(raw; design, experiment=revised)
    spec = SSA.SSAExecutionSpec([0.0], 1, 0, "0"^32)
    captured = SSA.run_experiment_json(SSA.to_json(design), SSA.to_json(experiment), SSA.to_json(spec); fir_raw=stale)
    @test JSON.parse(captured.manifest)["category"] == "source-identity"
    record = SSA.run_experiment(design, experiment, spec)
    @test_throws SSA.SSAError SSA.read_run_record(record.manifest, record.result; design, experiment,
                                                  fir=standalone, spec)
end

@testset "P05 Philox and exact selection" begin
    vectors = catalog("rng-vectors.json")
    words(row, field) = Tuple(parse.(UInt32, row[field]; base=16))
    hex(words) = [string(word; base=16, pad=8) for word in words]
    for (i, row) in enumerate(vectors["published"])
        observed = hex(SSA._philox(words(row, "counter"), words(row, "key")))
        witness_receipt("philox", "published-$(i-1)", "Philox block", row["words"], observed)
        @test observed == row["words"]
    end
    for (i, row) in enumerate(vectors["streams"])
        row["backend"] == SSA.PROFILE || continue
        key = SSA._key(row["seed"], row["backend"])
        stream = SSA.Stream(key, row["replicate"])
        stream.block = row["block"]
        expected = Dict("key" => row["key"], "words" => row["words"],
                        "uniform" => parse.(Float64, row["uniform"]))
        observed = Dict("key" => hex(key), "words" => hex(SSA._philox(words(row, "counter"), key)),
                        "uniform" => [SSA._draw!(stream), SSA._draw!(stream)])
        witness_receipt("philox", "stream-$(i-1)", "Philox stream", expected, observed)
        @test observed == expected
    end
    stream = SSA.Stream((UInt32(0), UInt32(0)), 0)
    stream.block = typemax(UInt64)
    @test 0 < SSA._draw!(stream) < 1
    @test 0 < SSA._draw!(stream) < 1
    @test_throws SSA.SSAError SSA._draw!(stream)
    for row in catalog("controls.json")["selection"]
        hazards = [SSA._units(rate isa String ? parse(Float64, rate) : Float64(rate)) for rate in row["rates"]]
        observed = SSA._select(hazards, sum(hazards), parse(Float64, row["uniform"])) - 1
        witness_receipt("selection", row["id"], "exact selector", row["index"], observed)
        @test observed == row["index"]
    end
end

@testset "P05 scripted boundaries" begin
    for witness in catalog("controls.json")["boundary"]
        @testset "$(witness["id"])" begin
            id, first_clock = witness["id"], witness["now"]
            initial = id in ("reactivation", "absorption", "nonadvancing-clock") ? 0 : 1
            rate = first_clock == 0 ? log(2.0) : floatmax(Float64)
            case = Dict{String,Any}("initial" => Dict("x" => initial),
                "channels" => [Dict("from" => "x", "to" => nothing, "rate" => rate)])
            addition = get(witness, "addition", nothing)
            if addition !== nothing || first_clock > 0
                case["addition"] = Dict("time" => something(addition, first_clock),
                                        "count" => first_clock > 0 ? 1 : 2)
            end
            d, e = case_sources(case)
            kernel = SSA._kernel(SSA.compile_experiment(d, e))
            candidate = get(witness, "candidate", nothing)
            wait = candidate === nothing || first_clock > 0 ? 0.5 : exp(-rate * candidate)
            following = addition === nothing ? 0.5 : 2.0^-53
            pairs = id == "reactivation" ? [2.0^-53] : [wait, following, 2.0^-53]
            drawn = Ref(0)
            draw() = pairs[drawn[] += 1]
            grid = sort!(unique([witness["sample"], witness["horizon"]]))
            spec = SSA.SSAExecutionSpec(grid, 1, get(witness, "budget", 10), "0"^32)
            action = witness["action"]
            if action in ("resource-exhaustion", "numerical-arithmetic")
                failure = try
                    SSA._replicate(kernel, spec, 0, draw)
                catch error
                    error
                end
                @test failure isa SSA.SSAError
                expected = Dict("category" => action, "clock" => first_clock, "draws" => 1)
                observed = Dict("category" => failure.category, "clock" => failure.last_clock, "draws" => drawn[])
                witness_receipt("boundary", id, "scripted replicate", expected, observed)
                @test observed == expected
            else
                counts, events = SSA._replicate(kernel, spec, 0, draw)
                expected = startswith(action, "react") ? 0 : initial
                if startswith(action, "add")
                    expected += 2
                end
                pending = id == "observation-retains-clock"
                expected = Dict("first_count" => expected, "events" => witness["select_draws"] + pending,
                                "draws" => witness["wait_draws"] + witness["select_draws"] + pending +
                                           (addition !== nothing && addition < witness["horizon"]))
                observed = Dict("first_count" => only(first(counts)), "events" => events, "draws" => drawn[])
                witness_receipt("boundary", id, "scripted replicate", expected, observed)
                @test observed == expected
            end
        end
    end
end

@testset "P05 capture, checked readback and arithmetic failures" begin
    _, design, experiment, fir = load_witness()
    spec = SSA.SSAExecutionSpec([-0.0], 1, typemax(UInt64), "0"^32)
    record = SSA.run_experiment(design, experiment, spec)
    checked = SSA.read_run_record(SSA.manifest_bytes(record), SSA.result_bytes(record); design, experiment, fir, spec)
    @test record.manifest == checked.manifest
    @test occursin("18446744073709551615", record.manifest)
    @test occursin("-0.0", record.result)
    wrong = JSON.parse(record.result)
    wrong["replicates"][1]["counts"] = [[3]]
    wrong["replicates"][1]["observables"] = [[3]]
    wrong = JSON.json(wrong)
    manifest = replace(record.manifest, SSA._sha(record.result) => SSA._sha(wrong))
    @test_throws SSA.SSAError SSA.read_run_record(manifest, wrong; design, experiment, fir, spec)
    d, e = SSA.to_json(design), SSA.to_json(experiment)
    failure = SSA.run_experiment_json(d, e, "!")
    @test JSON.parse(failure.manifest)["fir_digest"] == SSA.digest(fir)
    @test SSA.read_preflight_record(failure.manifest; design_raw=d, experiment_raw=e, execution_raw="!").manifest == failure.manifest
    counts = [1, SSA.MAX_COUNT]
    @test_throws SSA.SSAError SSA._apply!(counts, [(1, -1), (2, 1)])
    @test counts == [1, SSA.MAX_COUNT]
    ode = Fenix.Execution.ODEExecutionSpec(; time_grid=(0.0,), method="Tsit5", rtol=1e-8,
                                           atol=1e-10, max_step=1.0, max_nfev=100)
    @test_throws MethodError Fenix.Execution.solve_ode(fir, ode)
    @test_throws SSA.SSAError SSA.solve_ssa(nothing, spec)
    for add in (false, true)
        case = Dict{String,Any}("initial" => Dict("x" => add ? SSA.MAX_COUNT : 1, "y" => SSA.MAX_COUNT),
            "channels" => [Dict("from" => "x", "to" => "y", "rate" => add ? 0.0 : 1e100)])
        if add
            case["addition"] = Dict("time" => 1, "count" => 1)
        end
        d, e = case_sources(case)
        failure = SSA.run_experiment(d, e, SSA.SSAExecutionSpec([1.0], 1, 1, "0"^32))
        progress = JSON.parse(failure.manifest)
        @test progress["category"] == "count-range"
        @test progress["last_clock"] == 0.0
        @test progress["applied_events"] == 0
    end
    for (rate, initial, n, category) in (
        (nextfloat(0.0), 1, 1, "numerical-arithmetic"),
        (floatmax(Float64), 1, 2, "numerical-arithmetic"),
        (1e100, SSA.MAX_COUNT, 1, "count-range"),
        (1e100, 1, 1, "resource-exhaustion"),
    )
        d, e = case_sources(Dict("initial" => Dict("x" => initial),
            "channels" => fill(Dict("from" => nothing, "to" => "x", "rate" => rate), n)))
        budget = category == "resource-exhaustion" ? 0 : 3
        exec = SSA.SSAExecutionSpec([1.0], 1, budget, "0"^32)
        failure = SSA.run_experiment(d, e, exec)
        @test JSON.parse(failure.manifest)["category"] == category
        @test failure.result === nothing
        model = SSA.compile_experiment(d, e)
        @test SSA.read_run_record(failure.manifest, nothing; design=d, experiment=e,
                                 fir=model, spec=exec).manifest == failure.manifest
    end
end

include("rejections.jl")
