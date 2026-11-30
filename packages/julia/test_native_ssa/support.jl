include("../examples/p05/ssa_example.jl")

function load_witness()
    witness = catalog("wire-record.json")
    design = SSA.read_design(JSON.json(witness["design"]))
    experiment = SSA.read_experiment(JSON.json(witness["experiment"]), design)
    fir = SSA.read_fir(JSON.json(witness["fir"]); design, experiment)
    witness, design, experiment, fir
end

const REPLICATES = 32768
study_execution(case, profile=SSA.PROFILE) = case_execution(case, profile; replicates=REPLICATES)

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
