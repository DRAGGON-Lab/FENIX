const HEADER = Dict("kind" => "SSARunManifest", "schema_version" => RECORD_VERSION)
const COMMON = "kind schema_version status sources fir_digest execution backend"
const PROGRESS = "phase category completed_replicates failed_replicate last_clock applied_events"
const PREFLIGHT_ERRORS = ("input", "capability", "source-identity")
const EXECUTION_ERRORS = (PREFLIGHT_ERRORS..., "count-range", "numerical-arithmetic",
                          "resource-exhaustion", "rng-exhaustion")

struct SSARunRecord
    manifest::String
    result::Union{Nothing,String}
end
manifest_bytes(record::SSARunRecord) = Vector{UInt8}(codeunits(record.manifest))
result_bytes(record::SSARunRecord) = record.result === nothing ? nothing : Vector{UInt8}(codeunits(record.result))

function _backend()
    source = reduce(vcat, [read(joinpath(@__DIR__, name)) for name in
                           ("execution.jl", "model.jl", "records.jl", "wire.jl")])
    Dict("profile" => PROFILE, "engine_build" => "Fenix/$(Base.pkgversion(parentmodule(@__MODULE__))) sha256:$(_sha(source))",
         "numerical_environment" => "Julia $(VERSION_STRING) $(Sys.KERNEL)/$(Sys.ARCH); OpenLibm; nearest-even, gradual underflow, no reassociation",
         "rng" => "philox4x32-10", "rng_version" => "fenix-native/0.1.0", "stream_policy" => STREAM)
end
const VERSION_STRING = string(Base.VERSION)

function _base(sources, fir, spec)
    merge(HEADER, Dict("sources" => sources, "fir_digest" => fir === nothing ? nothing : digest(fir),
                       "execution" => spec === nothing ? nothing : to_dict(spec), "backend" => _backend()))
end
function _failure(base, phase, error)
    record = merge(base, Dict("status" => "failure", "phase" => phase, "category" => error.category,
        "completed_replicates" => something(error.replicate, 0), "failed_replicate" => error.replicate,
        "last_clock" => error.last_clock, "applied_events" => error.applied_events))
    SSARunRecord(_emit(record), nothing)
end
function _capture(fir, spec)
    base = _base(_sources(fir), fir, spec)
    result = try
        solve_ssa(fir, spec)
    catch error
        error isa SSAError && error.replicate !== nothing || rethrow()
        return _failure(base, "execution", error)
    end
    counters = [_integer(item, 0, typemax(UInt64); T=UInt64) for item in _parse(result.counters)]
    manifest = merge(base, Dict("status" => "success", "result_sha256" => _sha(result.payload),
                                "reaction_counts" => counters))
    SSARunRecord(_emit(manifest), result.payload)
end
function run_experiment(design::Design, experiment::Experiment, spec::SSAExecutionSpec)
    spec.profile == PROFILE || _fail("native Julia execution settings required", "capability")
    _capture(compile_experiment(design, experiment), spec)
end
function _inputs(design_raw, experiment_raw, execution_raw, fir_raw, profile)
    sources = fir = spec = error = nothing
    try
        design = read_design(design_raw)
        experiment = read_experiment(experiment_raw, design)
        sources = Dict("design" => reference(design), "experiment" => reference(experiment))
        fir = fir_raw === nothing ? compile_experiment(design, experiment) :
              read_fir(fir_raw; design, experiment)
    catch exc
        exc isa SSAError || rethrow()
        error = exc
    end
    try
        checked = read_execution_spec(execution_raw)
        checked.profile == profile || _fail("execution settings must match the producing profile", "capability")
        spec = checked
    catch exc
        exc isa SSAError || rethrow()
        error === nothing && (error = exc)
    end
    sources, fir, spec, error
end
function _environment_failure()
    try
        _binary64_environment()
        nothing
    catch error
        error isa SSAError || rethrow()
        error
    end
end

function run_experiment_json(design_raw, experiment_raw, execution_raw; fir_raw=nothing)
    sources, fir, spec, error = _inputs(design_raw, experiment_raw, execution_raw, fir_raw, PROFILE)
    error === nothing && (error = _environment_failure())
    error === nothing ? _capture(fir, spec) : _failure(_base(sources, fir, spec), "preflight", error)
end

function _manifest(raw)
    value = _parse(raw)
    value isa Dict || _fail("expected manifest object")
    success = get(value, "status", nothing) == "success"
    _object(value, COMMON * (success ? " result_sha256 reaction_counts" : " " * PROGRESS))
    for (key, expected) in HEADER
        _equal(value[key], expected)
    end
    if value["sources"] !== nothing
        foreach(_reference!, values(_object(value["sources"], "design experiment")))
    end
    if value["fir_digest"] !== nothing
        _digest(value["fir_digest"])
    end
    if value["execution"] !== nothing
        value["execution"] = _spec(value["execution"])
    end
    backend = _object(value["backend"], "profile engine_build numerical_environment rng rng_version stream_policy")
    backend["profile"] in PROFILES || _fail("unknown backend profile", "capability")
    _equal(backend["rng"], "philox4x32-10")
    _equal(backend["stream_policy"], STREAM)
    for key in ("engine_build", "numerical_environment", "rng_version")
        backend[key] isa String && !isempty(backend[key]) || _fail("invalid backend metadata")
    end
    spec = value["execution"]
    if spec !== nothing
        _equal(backend["profile"], spec.profile, "source-identity")
    end
    if success
        _digest(value["result_sha256"])
        value["reaction_counts"] = [_integer(item, 0, typemax(UInt64); T=UInt64)
                                    for item in _array(value["reaction_counts"])]
    else
        _equal(value["status"], "failure")
        completed = value["completed_replicates"] = _integer(value["completed_replicates"])
        if value["phase"] == "preflight"
            _equal(completed, 0)
            for field in ("failed_replicate", "last_clock", "applied_events")
                _equal(value[field], nothing)
            end
            value["category"] in PREFLIGHT_ERRORS || _fail("invalid preflight category")
        else
            _equal(value["phase"], "execution")
            value["category"] in EXECUTION_ERRORS || _fail("invalid execution category")
            value["failed_replicate"] = _integer(value["failed_replicate"])
            value["last_clock"] = _number(value["last_clock"])
            value["applied_events"] = _integer(value["applied_events"], 0, typemax(UInt64); T=UInt64)
        end
    end
    value
end

function _bindings(value, sources, fir, spec)
    _equal(value["sources"], sources, "source-identity")
    _equal(value["fir_digest"], fir === nothing ? nothing : digest(fir), "source-identity")
    recorded = value["execution"]
    if spec === nothing
        _equal(recorded, nothing, "source-identity")
    else
        recorded isa SSAExecutionSpec && isequal(to_dict(recorded), to_dict(spec)) ||
            _fail("execution settings differ from expected settings", "source-identity")
    end
end

function _verify_result(payload, fir, spec, reaction_counts)
    result = _object(_parse(payload), "kind schema_version observation_times state_ids observable_ids replicates")
    _equal(result["kind"], "SSAResult")
    _equal(result["schema_version"], RECORD_VERSION)
    isequal(_grid(_array(result["observation_times"])), spec.observation_times) ||
        _fail("result grid differs from execution grid", "source-identity")
    kernel = _kernel(fir)
    _equal(result["state_ids"], kernel.state_ids)
    _equal(result["observable_ids"], kernel.observable_ids)
    rows = _array(result["replicates"])
    length(rows) == length(reaction_counts) == spec.replicate_count || _fail("incomplete replicate coverage")
    for (i, entry) in pairs(rows)
        row = _object(entry, "id counts observables")
        _equal(_integer(row["id"]), i-1)
        counts, observed = _array(row["counts"]), _array(row["observables"])
        length(counts) == length(observed) == length(spec.observation_times) || _fail("incorrect sample coverage")
        events = reaction_counts[i]
        events <= spec.max_events || _fail("reaction count exceeds budget")
        events == 0 || spec.observation_times[end] > 0 || _fail("zero horizon cannot have applied reactions")
        expected = copy(kernel.initial)
        addition = 1
        for (time, count_row, obs_row) in zip(spec.observation_times, counts, observed)
            sampled = [_integer(item) for item in _array(count_row)]
            length(sampled) == length(kernel.initial) || _fail("incorrect sample width")
            _equal([_integer(item) for item in _array(obs_row)], sampled[kernel.observed])
            if events == 0
                while addition <= length(kernel.schedule) && kernel.schedule[addition][1] <= time
                    _apply!(expected, kernel.schedule[addition][2])
                    addition += 1
                end
            end
            if events == 0 || time == 0
                _equal(sampled, expected)
            end
        end
    end
end

_raw_text(raw::String) = raw
_raw_text(raw::Vector{UInt8}) = String(copy(raw))
function read_run_record(manifest_raw::RawJSON, result_raw::Union{Nothing,RawJSON};
                         design::Design, experiment::Experiment, fir::FIR, spec::SSAExecutionSpec)
    _match_fir(fir, compile_experiment(design, experiment))
    raw = _raw_text(manifest_raw)
    value = _manifest(raw)
    _bindings(value, _sources(fir), fir, spec)
    payload = result_raw === nothing ? nothing : _raw_text(result_raw)
    if value["status"] == "success"
        payload !== nothing || _fail("success requires result bytes")
        _equal(_sha(payload), value["result_sha256"], "source-identity")
        _verify_result(payload, fir, spec, value["reaction_counts"])
    else
        _equal(payload, nothing)
        _equal(value["phase"], "execution")
        completed, clock, events = value["completed_replicates"], value["last_clock"], value["applied_events"]
        value["failed_replicate"] == completed < spec.replicate_count &&
            clock < spec.observation_times[end] && events <= spec.max_events ||
            _fail("invalid failed replicate progress")
        clock != 0 || events == 0 || _fail("reactions cannot occur at initial time")
        value["category"] != "resource-exhaustion" || events == spec.max_events ||
            _fail("reaction budget must be exhausted")
    end
    SSARunRecord(raw, payload)
end

"""
Verify portable input failures against the recorded producer profile.
Replay numerical-environment checks only for a matching native build and environment.
"""
function read_preflight_record(manifest_raw::RawJSON; design_raw, experiment_raw, execution_raw, fir_raw=nothing)
    raw = _raw_text(manifest_raw)
    value = _manifest(raw)
    _equal(get(value, "phase", nothing), "preflight")
    backend = value["backend"]
    sources, fir, spec, error = _inputs(design_raw, experiment_raw, execution_raw, fir_raw, backend["profile"])
    error === nothing && backend == _backend() && (error = _environment_failure())
    error !== nothing || _fail("supplied inputs passed preflight")
    _bindings(value, sources, fir, spec)
    _equal(value["category"], error.category)
    SSARunRecord(raw, nothing)
end
