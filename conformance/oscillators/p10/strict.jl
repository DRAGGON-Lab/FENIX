# Strict study-only integration under the locked SciML conformance environment.
using DelimitedFiles, JSON, LinearAlgebra, SHA, UUIDs

const SciML = Base.require(Base.PkgId(UUID("0bca4576-84f4-4d90-8ffe-ffa030f20462"), "SciMLBase"))
const Tsit = Base.require(Base.PkgId(UUID("b1df2697-797e-41e3-8120-5422d3b24e4a"), "OrdinaryDiffEqTsit5"))
const Rosen = Base.require(Base.PkgId(UUID("43230ef6-c299-4910-a778-202eb28ce4ce"), "OrdinaryDiffEqRosenbrock"))
const PREVIOUS = (3, 1, 2)

struct StrictFailure <: Exception
    condition::String
    time::Union{Nothing,Float64}
    state::Union{Nothing,String}
    value
end

function kernel(case)
    rates = case["parameters"]
    community = haskey(case, "populations")
    d = length(case["initial_counts"])
    volume = community ? case["cell_volumes_L"] : fill(case["cell_volume_L"], 3)
    sensor = community ? [6 + 3*(i-1) + PREVIOUS[i] for i in 1:3] : [3+i for i in PREVIOUS]
    linear = zeros(d,d)
    for i in 1:3
        linear[i,i] = -rates["mrna_decay"][i]
        linear[i+3,i] = rates["translation"][i]
        linear[i+3,i+3] = -rates["protein_decay"][i]
    end
    if community
        populations = case["populations"]
        medium = case["medium_volume_L"]
        for k in 1:3
            external = 15+k
            linear[external,external] = -rates["medium_signal_decay"][k]
            for j in 1:3
                inner = 6+3*(j-1)+k
                outward = rates["export"][j][k]
                inward = rates["import"][j][k] * volume[j] / medium
                linear[inner,inner] = -rates["intracellular_signal_decay"][j][k] - outward
                linear[inner,external] = inward
                linear[external,inner] = populations[j]*outward
                linear[external,external] -= populations[j]*inward
                j == k && (linear[inner,k+3] = rates["signal_synthesis"][k])
            end
        end
    end
    return linear, sensor, volume
end

function repression(count, volume, threshold, exponent)
    density = count/volume
    if density <= threshold
        ratio = density/threshold
        power = ratio^exponent
        value = 1/(1+power)
        derivative = -exponent*ratio^(exponent-1)/(1+power)^2/threshold/volume
    else
        ratio = threshold/density
        power = ratio^exponent
        value = power/(1+power)
        derivative = -exponent*power/(1+power)^2/count
    end
    return value, derivative
end

function jacobian!(matrix, state, case, linear, sensors, volumes)
    copyto!(matrix, linear)
    rates = case["parameters"]
    for i in 1:3
        _, slope = repression(state[sensors[i]], volumes[i], rates["threshold_density"][i], rates["hill_n"][i])
        matrix[i,sensors[i]] = rates["induced"][i]*slope
    end
end

function integrate(job, method)
    case, columns = job["case"], job["columns"]
    rates = case["parameters"]
    linear, sensors, volumes = kernel(case)
    initial = Float64.(case["initial_counts"])
    grid = collect(0.0:job["sample_step_s"]:job["end_s"])
    calls = Ref(0)
    function check_stage(u, t)
        index = findfirst(!isfinite, u)
        index === nothing || throw(StrictFailure("NONFINITE_STAGE", t, columns[index], string(u[index])))
        for i in sensors
            u[i] >= 0 || throw(StrictFailure("NEGATIVE_SENSOR_STAGE", t, columns[i], u[i]))
        end
    end
    function rhs!(du, u, _, t)
        calls[] < job["max_nfev"] || throw(StrictFailure("RHS_BUDGET", t, nothing, nothing))
        calls[] += 1
        check_stage(u,t)
        mul!(du,linear,u)
        for i in 1:3
            activation, _ = repression(u[sensors[i]], volumes[i], rates["threshold_density"][i], rates["hill_n"][i])
            du[i] += rates["basal"][i] + rates["induced"][i]*activation
        end
        index = findfirst(!isfinite, du)
        index === nothing || throw(StrictFailure("NONFINITE_RHS", t, columns[index], string(du[index])))
        return nothing
    end
    function jac!(matrix, state, _, t)
        check_stage(state,t)
        jacobian!(matrix,state,case,linear,sensors,volumes)
        all(isfinite,matrix) || throw(StrictFailure("NONFINITE_JACOBIAN", t, nothing, nothing))
        return nothing
    end
    tgrad!(out,_,_,_) = fill!(out,0.0)
    f = SciML.ODEFunction{true}(rhs!;jac=jac!,tgrad=tgrad!)
    problem = SciML.ODEProblem(f,initial,(0.0,Float64(job["end_s"])))
    algo = method == "Tsit5" ? Tsit.Tsit5() : Rosen.Rodas5P()
    try
        sol = SciML.solve(problem,algo; reltol=job["rtol"],abstol=job["atol"],
            dtmax=job["max_step_s"],saveat=grid,save_start=true,save_end=true,
            save_everystep=false,dense=false,adaptive=true,dt=nothing,force_dtmin=false,
            maxiters=1_000_000,callback=nothing)
        SciML.successful_retcode(sol.retcode) ||
            throw(StrictFailure("SOLVER_FAILURE", isempty(sol.t) ? nothing : last(sol.t), nothing, string(sol.retcode)))
        for (row,t) in enumerate(grid)
            row <= length(sol.t) && row <= length(sol.u) && isequal(sol.t[row],t) &&
                length(sol.u[row]) == length(columns) || throw(StrictFailure("REQUESTED_GRID", t, nothing, nothing))
            for (i,value) in enumerate(sol.u[row])
                isfinite(value) || throw(StrictFailure("NONFINITE_RETURNED_COUNT", t, columns[i], string(value)))
                value >= 0 || throw(StrictFailure("NEGATIVE_RETURNED_COUNT", t, columns[i], value))
            end
        end
        length(sol.t) == length(sol.u) == length(grid) ||
            throw(StrictFailure("REQUESTED_GRID", nothing, nothing, "extra samples"))
        return Dict("status"=>"PASS", "rhs_calls"=>calls[], "nfev"=>sol.stats.nf,
                    "njev"=>sol.stats.njacs, "nw"=>sol.stats.nw), hcat(grid,stack(sol.u;dims=1))
    catch ex
        ex isa StrictFailure || rethrow()
        return Dict("status"=>"FAIL", "rhs_calls"=>calls[], "condition"=>ex.condition,
                    "time_s"=>ex.time, "state_id"=>ex.state, "value"=>ex.value), nothing
    end
end

function main(input, outdir, probes_path)
    input_bytes = read(input)
    settings = JSON.parse(String(copy(input_bytes)))
    outcomes = []
    for job in settings["runs"], method in ("Tsit5","Rodas5P")
        case, setting = job["case"]["id"], job["setting"]
        outcome, trace = integrate(job,method)
        receipt = merge(outcome,Dict("case"=>case,"method"=>method,"setting"=>setting))
        if trace !== nothing
            name = "$case-$method-$setting.csv"
            path = joinpath(outdir,name)
            open(path,"w") do io
                println(io,join(vcat("# time_s",job["columns"]),","))
                writedlm(io,trace,',')
            end
            receipt["trace"] = name
            receipt["sha256"] = bytes2hex(sha256(read(path)))
        end
        push!(outcomes,receipt)
        println("$case $method $setting ", outcome["status"], " ", get(outcome,"condition",""))
    end
    probes = JSON.parsefile(probes_path)
    jacobians = map(probes["cases"]) do case
        linear,sensors,volumes = kernel(case)
        state = Float64.(case["initial_counts"])
        matrix = similar(linear)
        jacobian!(matrix,state,case,linear,sensors,volumes)
        ids = [role * string(i) for role in ("m", "p") for i in 1:3]
        if haskey(case, "populations")
            append!(ids, ["a$j$k" for j in 1:3 for k in 1:3])
            append!(ids, ["e$k" for k in 1:3])
        end
        Dict("case"=>case["id"], "row_state_ids"=>ids, "column_state_ids"=>ids,
             "matrix"=>[collect(row) for row in eachrow(matrix)])
    end
    report = Dict("julia"=>string(VERSION),"scimlbase"=>string(pkgversion(SciML)),
                  "tsit5"=>string(pkgversion(Tsit)),"rosenbrock"=>string(pkgversion(Rosen)),
                  "input_sha256"=>bytes2hex(sha256(input_bytes)),"runs"=>outcomes,"jacobians"=>jacobians)
    open(joinpath(outdir,"sciml.json"),"w") do io
        JSON.print(io,report,2)
        println(io)
    end
end

main(ARGS...)
