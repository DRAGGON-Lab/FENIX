# Each key is checked against the exact accepted ID and diagnostic.
@testset "P05 accepted rejection witnesses" begin
    witness, design, experiment, fir = load_witness()
    spec = SSA.SSAExecutionSpec([0.0], 2, 0, "0"^32)
    root = dirname(dirname(FIXTURES))

    function initial(token)
        raw = replace(JSON.json(witness["experiment"]), "\"count\":2" => "\"count\":" * token)
        SSA.read_experiment(raw, design)
    end
    function execution_failure(channels, counts; add=false)
        case = Dict{String,Any}("initial" => counts, "channels" => channels)
        if add
            case["addition"] = Dict("time" => 1, "count" => 1)
        end
        d, e = case_sources(case)
        SSA.solve_ssa(SSA.compile_experiment(d, e), SSA.SSAExecutionSpec([1.0], 1, 10, "0"^32))
    end
    function legacy(profile)
        raw, object = if profile == "p02"
            text = read(joinpath(root, "conformance", "canonicalization", "inputs", "fir-standalone.input"), String)
            text, Fenix.FIR.from_json(Fenix.FIR.FIRDocument, text)
        elseif profile == "p08"
            namespace = Fenix.Community
            folder = joinpath(root, "spec", "community", "examples")
            d = namespace.from_json(namespace.Design, read(joinpath(folder, "design.json"), String))
            e = namespace.from_json(namespace.Experiment, read(joinpath(folder, "experiment.json"), String); design=d)
            text = read(joinpath(folder, "fir.json"), String)
            text, namespace.from_json(namespace.FIR, text; experiment=e)
        else
            namespace = Fenix.Oscillators
            text = read(joinpath(root, "spec", "oscillators", "examples", "three-strain", "fir.json"), String)
            text, namespace.from_json(namespace.FIR, text)
        end
        dropped = try
            SSA.solve_ssa(object, spec)
        catch error
            error
        end
        @test dropped isa SSA.SSAError && dropped.category == "capability"
        SSA.read_fir(raw)
    end
    function reaction(kind)
        value = if kind == "second-order"
            d, e = case_sources(Dict("initial" => Dict("x" => 2, "y" => 0),
                "channels" => [Dict("from" => "x", "to" => "y", "rate" => 1)]))
            current = SSA.to_dict(SSA.compile_experiment(d, e))
            current["model"]["reactions"][1]["reactants"][1]["count"] = 2
            current
        else
            current = SSA.to_dict(fir)
            current["model"]["reactions"][1]["microscopic_rate"] = Dict("operator" => kind)
            current
        end
        SSA.read_fir(JSON.json(value))
    end
    function schedule(rows)
        d = SSA.content(design)
        d["capabilities"]["ode"] = false
        revised = SSA.Design(d)
        SSA.Experiment(merge(SSA.content(experiment), Dict("design" => SSA.reference(revised),
                                                           "interventions" => rows)), revised)
    end
    function growth()
        d = SSA.content(design)
        d["compartment"]["volume"] = Dict("operator" => "time")
        SSA.Design(d)
    end
    function stoichiometry()
        d, e = case_sources(Dict("initial" => Dict("x" => 1, "y" => 0),
                                  "channels" => [Dict("from" => "x", "to" => "y", "rate" => 1)]))
        value = SSA.to_dict(SSA.compile_experiment(d, e))
        value["model"]["reactions"][1]["updates"][1]["delta"] = 1
        SSA.read_fir(JSON.json(value))
    end
    function stale()
        value = deepcopy(witness["fir"])
        value["provenance"]["experiment"]["digest"] = "0"^64
        SSA.read_fir(JSON.json(value); design, experiment)
    end
    function truncated()
        record = SSA.run_experiment(design, experiment, spec)
        result = JSON.parse(record.result)
        pop!(result["replicates"])
        payload = JSON.json(result)
        manifest = replace(record.manifest, bytes2hex(sha256(record.result)) => bytes2hex(sha256(payload)))
        SSA.read_run_record(manifest, payload; design, experiment, fir, spec)
    end
    function exhausted()
        stream = SSA.Stream((UInt32(0), UInt32(0)), 0)
        stream.block = typemax(UInt64)
        SSA._draw!(stream)
        SSA._draw!(stream)
        SSA._draw!(stream)
    end

    birth(rate) = Dict("from" => nothing, "to" => "x", "rate" => rate)
    largest = birth(floatmax(Float64))
    add = Dict("time" => 1, "additions" => [Dict("state" => "x", "count" => 1)])
    cases = Dict(
        "negative-initial-count" => () -> initial("-1"),
        "fractional-count-token" => () -> initial("1.0"),
        "exponent-count-token" => () -> initial("1e0"),
        "boolean-count-token" => () -> initial("true"),
        "over-limit-count" => () -> initial("9007199254740992"),
        "birth-at-count-limit" => () -> execution_failure([birth(1e100)], Dict("x" => SSA.MAX_COUNT)),
        "conversion-at-product-limit" => () -> execution_failure(
            [Dict("from" => "x", "to" => "y", "rate" => 1e100)], Dict("x" => 1, "y" => SSA.MAX_COUNT)),
        "addition-overflow" => () -> execution_failure([birth(0.0)], Dict("x" => SSA.MAX_COUNT); add=true),
        "no-propensity-from-ode" => () -> legacy("p02"),
        "p08-ssa-ineligible" => () -> legacy("p08"),
        "p10-ssa-ineligible" => () -> legacy("p10"),
        "hill-hazard" => () -> reaction("hill"),
        "second-order" => () -> reaction("second-order"),
        "explicit-time-dependence" => () -> reaction("time"),
        "growth" => growth,
        "unsupported-intervention" => () -> schedule([Dict("time" => 1, "set_counts" => [Dict("state" => "x", "count" => 1)])]),
        "duplicate-addition-time" => () -> schedule([add, add]),
        "invalid-update-vector" => stoichiometry,
        "stale-experiment" => stale,
        "truncated-replicates" => truncated,
        "total-overflow" => () -> execution_failure([largest, largest], Dict("x" => 0)),
        "waiting-time-overflow" => () -> execution_failure([birth(nextfloat(0.0))], Dict("x" => 0)),
        "rng-wrap" => exhausted,
    )
    controls = catalog("controls.json")["rejection"]
    @test Set(keys(cases)) == Set(row["id"] for row in controls)
    for row in controls
        @testset "$(row["id"])" begin
            rejected = try
                cases[row["id"]]()
            catch error
                error
            end
            observed = rejected isa SSA.SSAError ? rejected.category : string(typeof(rejected))
            witness_receipt("rejection", row["id"], rejection_route(row["id"]), row["expected"], observed)
            @test rejected isa SSA.SSAError
            @test rejected isa SSA.SSAError && rejected.category == row["expected"]
        end
    end
    removal = try
        schedule([Dict("time" => 1, "additions" => [Dict("state" => "x", "count" => -1)])])
    catch error
        error
    end
    @test removal isa SSA.SSAError && removal.category == "capability"
end
