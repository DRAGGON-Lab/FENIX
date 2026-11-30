include("support.jl")
using Statistics

const FAMILY_SIZE = 38

function compare(samples, mass)
    frequencies = Dict{Int,Int}()
    for sample in samples
        frequencies[sample] = get(frequencies, sample, 0) + 1
    end
    distance, reference = big"0", big"0"
    observed = 0
    for point in sort!(collect(union(keys(frequencies), 0:length(mass)-1)))
        observed += get(frequencies, point, 0)
        if point < length(mass)
            reference += mass[point+1]
        end
        distance = max(distance, abs(BigFloat(observed)/REPLICATES - reference))
    end
    epsilon = sqrt(log(BigFloat(2FAMILY_SIZE)/big"0.01") / (2REPLICATES))
    bound = distance + epsilon + big"1e-25"
    expected = sum((i-1)*p for (i,p) in pairs(mass))
    variance = sum((i-1-expected)^2*p for (i,p) in pairs(mass))
    Dict("distance" => string(distance), "bound" => string(bound),
         "status" => bound <= big"0.03" ? "PASS" : "FAIL",
         "mean" => mean(samples), "variance" => var(samples),
         "reference_mean" => string(expected), "reference_variance" => string(variance))
end

function support(case, replicas, event_counts)
    name = case["id"]
    times = case["observation_times"]
    @assert length(replicas) == (name == "absorption" ? 1 : REPLICATES)
    for row in replicas, (t, counts) in zip(times, row["counts"])
        x = counts[1]
        @assert all(0 .<= counts .<= SSA.MAX_COUNT)
        if name == "birth"
            @assert x >= 2
        elseif name == "death"
            @assert x <= 8
        elseif name == "addition"
            @assert x <= (t < 1 ? 4 : 7)
        elseif name == "conversion"
            @assert x <= 12 && counts[2] >= 3 && sum(counts) == 15
        elseif name == "competing-conversion"
            @assert sum(counts) == 12
        end
    end
    if name == "absorption"
        @assert event_counts == [0] && only(replicas)["counts"] == [[0], [0], [0]]
    end
end

function compare_case(case, replicas)
    name, times = case["id"], case["observation_times"]
    comparisons = Dict{String,Any}[]
    at_time(t) = [row["counts"][findfirst(==(t), times)] for row in replicas]
    if name == "competing-conversion"
        for row in catalog("competition-reference.json")
            t = row["time"]
            t in case["marginals"] || continue
            tuples = sort!([(x, y, z, parse(BigFloat, mass)) for (x,y,z,mass) in row["joint"]])
            observed = at_time(t)
            for (i, projection) in pairs(("x", "y", "z"))
                marginal = [sum(term[4] for term in tuples if term[i] == n) for n in 0:12]
                check = compare(getindex.(observed, i), marginal)
                push!(comparisons, merge(check, Dict("time" => t, "projection" => projection)))
            end
            rank = Dict((x,y,z) => i-1 for (i,(x,y,z,_)) in pairs(tuples))
            check = compare([rank[Tuple(o)] for o in observed], getindex.(tuples, 4))
            push!(comparisons, merge(check, Dict("time" => t, "projection" => "joint lexicographic rank")))
        end
    else
        for oracle in catalog("marginals.json")
            time = oracle["time"]
            oracle["case"] == name && time in case["marginals"] || continue
            check = compare(first.(at_time(time)), parse.(BigFloat, oracle["pmf"]))
            push!(comparisons, merge(check, Dict("time" => time, "projection" => "x")))
        end
    end
    comparisons
end

function study(directory, revision; export_inputs=false)
    mkdir(directory)
    outcomes = Dict{String,Any}[]
    for case in registered_cases()
        name = case["id"]
        design, experiment = case_sources(case)
        fir = SSA.compile_experiment(design, experiment)
        spec = study_execution(case)
        if export_inputs
            for (suffix, raw) in (
                ("design.json", SSA.to_json(design)),
                ("experiment.json", SSA.to_json(experiment)),
                ("execution.json", SSA.to_json(spec)),
                ("fir.json", SSA.to_json(fir)),
                ("fir.jcs", SSA.identity_bytes(fir)),
            )
                write(joinpath(directory, "$name.$suffix"), raw)
            end
        end
        record = SSA.run_experiment(design, experiment, spec)
        manifest = JSON.parse(record.manifest)
        write(joinpath(directory, name * ".manifest.json"), record.manifest)
        if record.result !== nothing
            write(joinpath(directory, name * ".result.json"), record.result)
        end
        outcome = Dict{String,Any}("case" => name, "manifest_sha256" => bytes2hex(sha256(record.manifest)))
        try
            SSA.read_run_record(record.manifest, record.result; design, experiment, fir, spec)
            @assert manifest["status"] == "success"
            replicates = JSON.parse(record.result)["replicates"]
            support(case, replicates, manifest["reaction_counts"])
            comparisons = compare_case(case, replicates)
            outcome["comparisons"] = comparisons
            outcome["status"] = all(row -> row["status"] == "PASS", comparisons) ? "PASS" : "FAIL"
            for key in ("execution", "backend", "fir_digest", "result_sha256")
                outcome[key] = manifest[key]
            end
        catch error
            outcome["status"] = "FAIL"
            outcome["error"] = sprint(showerror, error, catch_backtrace())
        end
        push!(outcomes, outcome)
        println(name, " ", outcome["status"])
    end
    total = sum(length(get(row, "comparisons", [])) for row in outcomes)
    report = Dict("revision" => revision, "profile" => SSA.PROFILE, "family_size" => FAMILY_SIZE,
        "comparisons" => total, "fingerprints" => readlines(joinpath(FIXTURES, "SHA256SUMS")),
        "cases" => outcomes)
    write(joinpath(directory, "report.json"), JSON.json(report, 2) * "\n")
    @assert total == 19 && all(row -> row["status"] == "PASS", outcomes)
end
setprecision(BigFloat, 256) do
    length(ARGS) == 2 || length(ARGS) == 3 && ARGS[3] == "--export-inputs" ||
        error("usage: study.jl OUTPUT REVISION [--export-inputs]")
    study(ARGS[1], ARGS[2]; export_inputs=length(ARGS) == 3)
end
