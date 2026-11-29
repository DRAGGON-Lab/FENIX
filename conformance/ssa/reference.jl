# Independent analytic evaluator for proposed marginal expectations.
using JSON
using Test

const HERE = @__DIR__
const CASES = JSON.parsefile(joinpath(HERE, "cases.json"))["cases"]
const EXPECTED = JSON.parsefile(joinpath(HERE, "marginals.json"))

function cohort(n, p)
    [BigFloat(binomial(big(n), k)) * p^k * (1 - p)^(n-k) for k in 0:n]
end

function probability(terms, count)
    first = firstindex(terms)
    last = lastindex(terms)
    first <= count + 1 <= last ? terms[count + 1] : BigFloat(0)
end

function combine(first, second)
    [sum(a * probability(second, count - index + 1) for (index, a) in enumerate(first))
     for count in 0:(length(first) + length(second) - 2)]
end

function evaluate(case, time)
    t = BigFloat(time)
    n = case["initial"]["x"]
    rates = Dict{Tuple{Any,Any},BigFloat}(
        (entry["from"], entry["to"]) => BigFloat(entry["rate"])
        for entry in case["channels"]
    )
    death = get(rates, ("x", nothing), get(rates, ("x", "y"), BigFloat(0)))
    birth = get(rates, (nothing, "x"), BigFloat(0))
    survival = exp(-death*t)
    arrivals = iszero(death) ? birth*t : birth * (-expm1(-death*t)) / death
    mean = n*survival + arrivals
    variance = n*survival*(-expm1(-death*t)) + arrivals
    terms = cohort(n, survival)

    addition = get(case, "addition", nothing)
    if addition !== nothing && time >= addition["time"]
        age = t - addition["time"]
        p = exp(-death*age)
        k = addition["count"]
        terms = combine(terms, cohort(k, p))
        mean += k*p
        variance += k*p*(-expm1(-death*age))
    end
    tail = BigFloat(0)
    if arrivals > 0
        scale = exp(-arrivals)
        poisson = [scale * arrivals^k / factorial(big(k)) for k in 0:64]
        terms = combine(terms, poisson)
        tail = scale * arrivals^65 / factorial(big(65)) / (1 - arrivals/66)
    end
    return terms, mean, variance, tail
end

@testset "Independent P05 analytic references" begin
    for precision in (512, 1024)
        setprecision(BigFloat, precision) do
            tolerance = parse(BigFloat, "1e-44")
            expected_keys = [(case["id"], time) for case in CASES for time in case["observation_times"]]
            @test [(row["case"], row["time"]) for row in EXPECTED] == expected_keys
            for (case, time) in ((case, time) for case in CASES for time in case["observation_times"])
                row = only(filter(r -> r["case"] == case["id"] && r["time"] == time, EXPECTED))
                terms, mean, variance, tail = evaluate(case, time)
                expected_terms = parse.(BigFloat, row["pmf"])
                @test length(terms) == length(expected_terms)
                @test maximum(abs.(terms .- expected_terms)) <= tolerance
                @test abs(mean - parse(BigFloat, row["mean"])) <= tolerance
                @test abs(variance - parse(BigFloat, row["variance"])) <= tolerance
                @test tail < parse(BigFloat, "1e-25")
                @test abs(1 - sum(terms) - tail/2) <= tail/2 + tolerance
                reported_tail = parse(BigFloat, row["tail_bound"])
                @test abs(tail - reported_tail) <= abs(tail) * parse(BigFloat, "1e-15")
            end
        end
    end
end

@testset "Independent P05 competing conversion" begin
    case = JSON.parsefile(joinpath(HERE, "competition.json"))
    expected = JSON.parsefile(joinpath(HERE, "competition-reference.json"))
    @test [row["time"] for row in expected] == case["observation_times"]
    for precision in (512, 1024)
        setprecision(BigFloat, precision) do
            n = case["initial"]["x"]
            a, b = (BigFloat(channel["rate"]) for channel in case["channels"])
            tau = parse(BigFloat, "1e-44")
            for row in expected
                elapsed = (a + b) * BigFloat(row["time"])
                q = exp(-elapsed)
                left = -expm1(-elapsed)
                probabilities = (q, left * a / (a + b), left * b / (a + b))
                triples = [(x, y, n - x - y) for x in 0:n for y in 0:n-x]
                @test [Tuple(entry[1:3]) for entry in row["joint"]] == triples
                total_mass = BigFloat(0)
                for (entry, triple) in zip(row["joint"], triples)
                    coefficient = factorial(big(n)) ÷ prod(factorial(big(k)) for k in triple)
                    mass = coefficient * prod(p^k for (p, k) in zip(probabilities, triple))
                    @test abs(mass - parse(BigFloat, entry[4])) <= tau
                    total_mass += mass
                end
                @test abs(total_mass - 1) <= tau
                @test [entry["state"] for entry in row["moments"]] == ["x", "y", "z"]
                for (p, entry) in zip(probabilities, row["moments"])
                    @test abs(n*p - parse(BigFloat, entry["mean"])) <= tau
                    @test abs(n*p*(1-p) - parse(BigFloat, entry["variance"])) <= tau
                end
            end
        end
    end
end
