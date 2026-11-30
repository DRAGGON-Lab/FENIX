function _grid(values)
    values isa Union{Tuple,AbstractVector} || _fail("expected observation time array or tuple")
    grid = Tuple(_number(value) for value in values)
    !isempty(grid) && all(i -> grid[i-1] < grid[i], 2:length(grid)) ||
        _fail("observation times must be nonempty and strictly increasing")
    grid
end

struct SSAExecutionSpec
    observation_times::Tuple{Vararg{Float64}}
    replicate_count::Int64
    max_events::UInt64
    root_seed::String
    profile::String
    function SSAExecutionSpec(observation_times, replicate_count, max_events, root_seed; profile=PROFILE)
        profile in PROFILES || _fail("unsupported SSA profile", "capability")
        new(_grid(observation_times), _integer(replicate_count, 1),
            _integer(max_events, 0, typemax(UInt64); T=UInt64),
            _text(root_seed, r"\A[0-9a-f]{32}\z"), profile)
    end
end
to_dict(spec::SSAExecutionSpec) = Dict{String,Any}("kind" => "SSAExecutionSpec",
    "schema_version" => RECORD_VERSION, "profile" => spec.profile,
    "observation_times" => collect(spec.observation_times), "replicate_count" => spec.replicate_count,
    "max_events" => spec.max_events, "root_seed" => spec.root_seed)
to_json(spec::SSAExecutionSpec) = _emit(to_dict(spec))
function _spec(value)
    row = _object(value, "kind schema_version profile observation_times replicate_count max_events root_seed")
    _equal(row["kind"], "SSAExecutionSpec")
    _equal(row["schema_version"], RECORD_VERSION, "capability")
    SSAExecutionSpec(_array(row["observation_times"]), row["replicate_count"], row["max_events"],
                     row["root_seed"]; profile=row["profile"])
end
read_execution_spec(raw) = _spec(_parse(raw))

_lowword(value::UInt64) = value % UInt32
_highword(value::UInt64) = UInt32(value >> 32)
function _philox(counter::NTuple{4,UInt32}, key::NTuple{2,UInt32})
    x0, x1, x2, x3 = counter
    k0, k1 = key
    for _ in 1:10
        p0 = UInt64(0xd2511f53) * x0
        p1 = UInt64(0xcd9e8d57) * x2
        x0, x1, x2, x3 = _highword(p1) ⊻ x1 ⊻ k0, _lowword(p1), _highword(p0) ⊻ x3 ⊻ k1, _lowword(p0)
        k0 += 0x9e3779b9
        k1 += 0xbb67ae85
    end
    (x0, x1, x2, x3)
end
function _key(root, profile)
    key = sha256(vcat(codeunits(STREAM), 0x00, codeunits(profile), 0x00, hex2bytes(root)))
    ntuple(2) do i
        offset = 4(i-1)
        foldl(|, (UInt32(key[offset+j]) << (8(j-1)) for j in 1:4); init=UInt32(0))
    end
end
_uniform(hi, lo) = ldexp(Float64(((UInt64(hi) << 32) | lo) >> 12) + 0.5, -52)

mutable struct Stream
    key::NTuple{2,UInt32}
    replicate::UInt64
    block::UInt64
    exhausted::Bool
    pending::Union{Nothing,Float64}
end
Stream(key, replica) = Stream(key, UInt64(replica), 0, false, nothing)
function _draw!(stream)
    if stream.pending !== nothing
        value = stream.pending::Float64
        stream.pending = nothing
        return value
    end
    stream.exhausted && _fail("Philox counter exhausted", "rng-exhaustion")
    a, b, c, d = _philox((_lowword(stream.block), _highword(stream.block),
                          _lowword(stream.replicate), _highword(stream.replicate)), stream.key)
    if stream.block == typemax(UInt64)
        stream.exhausted = true
    else
        stream.block += UInt64(1)
    end
    stream.pending = _uniform(c, d)
    _uniform(a, b)
end

# Binary64 values share the minimum subnormal as an exact common unit.
function _units(value::Float64)
    isfinite(value) && value >= 0 || _fail("nonfinite or negative hazard", "numerical-arithmetic")
    bits = reinterpret(UInt64, value)
    exponent = Int((bits >> 52) & 0x7ff)
    fraction = bits & 0x000fffffffffffff
    exponent == 0 ? BigInt(fraction) : BigInt(fraction | 0x0010000000000000) << (exponent - 1)
end
function _rounded_total(total::BigInt)
    shift = max(ndigits(total; base=2) - 53, 0)
    significand = total >> shift
    if shift > 0
        remainder = total - (significand << shift)
        half = big(1) << (shift-1)
        if remainder > half || (remainder == half && isodd(significand))
            significand += 1
        end
    end
    value = ldexp(Float64(significand), shift-1074)
    isfinite(value) || _fail("nonfinite total hazard", "numerical-arithmetic")
    value
end
function _select(hazards, total, uniform)
    # The native generator produces exactly these representable 53-bit values.
    numerator = UInt64(ldexp(uniform, 53))
    threshold = total * numerator
    prefix = big(0)
    for (index, hazard) in pairs(hazards)
        prefix += hazard
        (prefix << 53) > threshold && return index
    end
    _fail("selection fell outside cumulative hazard", "numerical-arithmetic")
end

struct Channel
    rate::Float64
    reactant::Int
    updates::Vector{Tuple{Int,Int64}}
end
struct Kernel
    state_ids::Vector{String}
    initial::Vector{Int64}
    observable_ids::Vector{String}
    observed::Vector{Int}
    channels::Vector{Channel}
    schedule::Vector{Tuple{Float64,Vector{Tuple{Int,Int64}}}}
end
function _kernel(fir)
    model = _model_snapshot(fir)
    states = String[row["id"] for row in model["states"]]
    positions = Dict(id => index for (index, id) in pairs(states))
    rates = Dict(row["id"] => Float64(row["value"]) for row in model["parameters"])
    updates(rows, weight) = Tuple{Int,Int64}[(positions[row["state"]], row[weight]) for row in rows]
    channels = Channel[]
    for row in model["reactions"]
        reactant = isempty(row["reactants"]) ? 0 : positions[only(row["reactants"])["state"]]
        push!(channels, Channel(rates[row["microscopic_rate"]], reactant, updates(row["updates"], "delta")))
    end
    schedule = [(Float64(row["time"]), updates(row["additions"], "count")) for row in model["interventions"]]
    Kernel(states, Int64[row["initial_count"] for row in model["states"]],
           String[row["id"] for row in model["observables"]],
           Int[positions[row["state"]] for row in model["observables"]], channels, schedule)
end

function _apply!(counts, updates)
    # Two admitted counts or a count and unit jump fit exactly in Int64.
    for (position, delta) in updates
        0 <= counts[position] + delta <= MAX_COUNT || _fail("molecular count overflow", "count-range")
    end
    for (position, delta) in updates
        counts[position] += delta
    end
end

function _replicate(kernel, spec, replicate, draw)
    state = copy(kernel.initial)
    times = spec.observation_times
    horizon = times[end]
    clock, events = 0.0, UInt64(0)
    sample = addition = 1
    rows = Vector{Int64}[]
    hazards = Vector{BigInt}(undef, length(kernel.channels))
    try
        while true
            while sample <= length(times) && times[sample] == clock
                push!(rows, copy(state))
                sample += 1
            end
            sample > length(times) && return rows, events
            due = addition <= length(kernel.schedule) ? kernel.schedule[addition][1] : Inf
            total = big(0)
            for (i, channel) in pairs(kernel.channels)
                propensity = channel.reactant == 0 ? channel.rate : channel.rate * Float64(state[channel.reactant])
                hazards[i] = _units(propensity)
                total += hazards[i]
            end
            candidate = Inf
            if total != 0
                rounded = _rounded_total(total)
                wait = -log(draw()) / rounded
                candidate = clock + wait
                isfinite(candidate) && wait > 0 && candidate > clock ||
                    _fail("nonfinite or nonadvancing clock", "numerical-arithmetic")
            end
            next = min(candidate, due, horizon)
            while sample <= length(times) && times[sample] < next
                push!(rows, copy(state))
                sample += 1
            end
            if due == next
                _apply!(state, kernel.schedule[addition][2])
                addition += 1
            elseif candidate == next
                events < spec.max_events || _fail("reaction budget exhausted", "resource-exhaustion")
                channel = _select(hazards, total, draw())
                _apply!(state, kernel.channels[channel].updates)
                events += UInt64(1)
            end
            clock = next
        end
    catch error
        error isa SSAError || rethrow()
        throw(SSAError(error.category, error.message, replicate, clock, events))
    end
end

function _binary64_environment()
    !Base.get_zero_subnormals() && rounding(Float64) == RoundNearest ||
        _fail("SSA requires nearest-even and gradual underflow", "capability")
    nothing
end

struct SSAResult
    payload::String
    counters::String
end
to_json(result::SSAResult) = result.payload
# All result integers are safely within the P01 native integer range.
to_dict(result::SSAResult) = _snapshot(_parse(result.payload))

function solve_ssa(fir, spec)
    fir isa FIR && spec isa SSAExecutionSpec && spec.profile == PROFILE ||
        _fail("verified P05 FIR and native Julia SSA settings required", "capability")
    _binary64_environment()
    kernel = _kernel(fir)
    key = _key(spec.root_seed, spec.profile)
    replicas, event_counts = Dict{String,Any}[], UInt64[]
    for replica in 0:spec.replicate_count-1
        stream = Stream(key, replica)
        counts, events = _replicate(kernel, spec, replica, () -> _draw!(stream))
        push!(replicas, Dict("id" => replica, "counts" => counts,
                            "observables" => [row[kernel.observed] for row in counts]))
        push!(event_counts, events)
    end
    payload = Dict("kind" => "SSAResult", "schema_version" => RECORD_VERSION,
                   "observation_times" => spec.observation_times, "state_ids" => kernel.state_ids,
                   "observable_ids" => kernel.observable_ids, "replicates" => replicas)
    SSAResult(_emit(payload), _emit(event_counts))
end
