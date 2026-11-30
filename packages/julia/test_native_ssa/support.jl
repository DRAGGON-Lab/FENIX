using Fenix, JSON, SHA
const SSA = Fenix.SSA
const FIXTURES = normpath(joinpath(@__DIR__, "..", "..", "..", "conformance", "ssa"))
catalog(name) = JSON.parsefile(joinpath(FIXTURES, name))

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

function load_witness()
    witness = catalog("wire-record.json")
    design = SSA.read_design(JSON.json(witness["design"]))
    experiment = SSA.read_experiment(JSON.json(witness["experiment"]), design)
    fir = SSA.read_fir(JSON.json(witness["fir"]); design, experiment)
    witness, design, experiment, fir
end

const REPLICATES = 32768
registered_cases() = [catalog("cases.json")["cases"]; catalog("competition.json")]

function case_execution(case, profile=SSA.PROFILE)
    seed = bytes2hex(sha256("fenix.p05.conformance.seed.v1\0" * case["id"])[1:16])
    absorption = case["id"] == "absorption"
    SSA.SSAExecutionSpec(case["observation_times"], absorption ? 1 : REPLICATES,
                         absorption ? 0 : 10000, seed; profile)
end

function witness_receipt(kind, name, route, expected, observed)
    path = get(ENV, "FENIX_SSA_WITNESSES", "")
    isempty(path) && return
    open(path, "a") do io
        println(io, JSON.json(Dict("kind" => kind, "id" => name, "route" => route,
                                   "expected" => expected, "observed" => observed)))
    end
end

function rejection_route(name)
    (endswith(name, "count") || endswith(name, "count-token")) && return "read_experiment"
    name in ("birth-at-count-limit", "conversion-at-product-limit", "addition-overflow",
             "total-overflow", "waiting-time-overflow") && return "solve_ssa"
    name in ("no-propensity-from-ode", "p08-ssa-ineligible", "p10-ssa-ineligible") &&
        return "solve_ssa and read_fir"
    name in ("unsupported-intervention", "duplicate-addition-time") && return "Experiment"
    get(Dict("growth" => "Design", "truncated-replicates" => "read_run_record",
             "rng-wrap" => "Philox stream"), name, "read_fir")
end
