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
