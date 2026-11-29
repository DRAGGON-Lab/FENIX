struct ODEResult
    text::String
    ODEResult(::_Verified,text) = new(text)
end

struct RunManifest
    text::String
    RunManifest(::_Verified,text) = new(text)
end

"""A source-verified result and manifest with original transport bytes."""
struct RunRecord
    result::ODEResult
    manifest::RunManifest
    RunRecord(::_Verified,result,manifest) = new(result,manifest)
end

to_json(doc::Union{ODEResult,RunManifest}) = doc.text
to_dict(doc::ODEResult) = _decode(doc.text,:result)
to_dict(doc::RunManifest) = _decode(doc.text,:manifest)
result_bytes(record::RunRecord) = Vector{UInt8}(codeunits(record.result.text))
manifest_bytes(record::RunRecord) = Vector{UInt8}(codeunits(record.manifest.text))
_fir_reference(digest) = Dict("schema_version"=>VERSION_P10,"canonicalization_version"=>VERSION_P10,"digest"=>digest)

function _result_metadata(model)
    states,observations = model["states"],model["observables"]
    fields = Dict("state_ids"=>[s["id"] for s in states],
                  "observable_ids"=>[o["id"] for o in observations],
                  "observable_state_ids"=>[o["state"] for o in observations])
    for (name,key) in (("units","unit"),("owners","owner"),("scopes","scope"))
        fields["state_$name"] = [s[key] for s in states]
        fields["observable_$name"] = [o[key] for o in observations]
    end
    fields
end

function _result(result,model,fir_digest)
    _dispatch(result,"schema_version",VERSION_P10,"")
    root = CONTRACTS["ode-result"]
    _schema(root,root,result)
    _need(result["fir_digest"] == fir_digest,"FIR_LINK","/fir_digest")
    for (key,expected) in _result_metadata(model)
        _need(result[key] == expected,"RESULT_ALIGNMENT","/$key")
    end
    times = result["times"]
    _need(all(times[i] > times[i-1] for i in 2:length(times)),"GRID","/times")
    for key in ("state_values","observable_values")
        _need(length(result[key]) == length(times),"DIMENSIONS","/$key")
    end
    columns = _observable_columns(model)
    for i in eachindex(times)
        states,copies = result["state_values"][i],result["observable_values"][i]
        _need(length(copies) == length(columns),"DIMENSIONS","/observable_values/$(i-1)")
        for (j,column) in enumerate(columns)
            _need(_bits(copies[j],states[column]),"OBSERVABLE_COPY","/observable_values/$(i-1)/$(j-1)")
        end
        if iszero(times[i])
            _need(all(states[j] == state["initial"] for (j,state) in enumerate(model["states"])),
                  "INITIAL_SAMPLE","/state_values/$(i-1)")
        end
    end
    nothing
end

"""Verify result shape and FIR alignment without source provenance or execution."""
function from_json(::Type{ODEResult},raw;fir::FIR)
    text = _text(raw)
    _result(_decode(text,:result),normalized_model(fir),digest(fir))
    ODEResult(_Verified(),text)
end

function _timestamp(stamp,path)
    try
        Results._timestamp(stamp,path)
    catch error
        error isa Results.ResultValidationError || rethrow()
        throw(ValidationError("TIMESTAMP",path))
    end
end

function _manifest(manifest,result,result_text,experiment,fir_digest)
    _manifest_schema(manifest)
    _need(manifest["fir"]["digest"] == fir_digest,"FIR_LINK","/fir/digest")
    for (key,doc) in (("design",experiment.design),("experiment",experiment))
        _need(_equal(manifest["sources"][key],_source_reference(doc)),"SOURCE_LINK","/sources/$key")
    end
    _need(manifest["output"]["sha256"] == _sha(result_text),"RESULT_CHECKSUM","/output/sha256")
    times = result["times"]
    execution,backend = manifest["execution"],manifest["backend"]
    grid = execution["time_grid"]
    _need(length(grid) == length(times) && all(_bits(a,b) for (a,b) in zip(grid,times)),
          "GRID","/execution/time_grid")
    zero = length(times) == 1 && iszero(only(times))
    _need(manifest["integration"] == (zero ? "skipped_zero_grid" : "performed"),"INTEGRATION","/integration")
    nfev = manifest["evaluations"]["nfev"]
    _need(nfev <= execution["max_nfev"] && (zero ? nfev == 0 : nfev > 0),
          "WORK_COUNT","/evaluations/nfev")
    if zero
        _need(all(iszero,values(backend["evaluations"])),"WORK_COUNT","/backend/evaluations")
    end
    if backend["profile"] == JULIA_PROFILE
        options = backend["solver"]["options"]
        _need(options["save_start"] == iszero(first(times)),"BACKEND_OPTIONS","/backend/solver/options/save_start")
    end
    for key in ("started_at_utc","finished_at_utc")
        _timestamp(manifest["timing"][key],"/timing/$key")
    end
    nothing
end

function _record(result_text,manifest_text,experiment,fir)
    result,manifest = _decode(result_text,:result),_decode(manifest_text,:manifest)
    fir_digest = digest(fir)
    _result(result,normalized_model(fir),fir_digest)
    _manifest(manifest,result,result_text,experiment,fir_digest)
    RunRecord(_Verified(),ODEResult(_Verified(),result_text),RunManifest(_Verified(),manifest_text))
end

function _read_record(raw_result,raw_manifest;experiment,expected_manifest_sha256=nothing,compile=compile_experiment)
    result,manifest = _text(raw_result),_text(raw_manifest)
    expected_manifest_sha256 === nothing ||
        _need(_sha(manifest) == expected_manifest_sha256,"MANIFEST_CHECKSUM","")
    _record(result,manifest,experiment,compile(experiment))
end

"""Recompile the exact source pair and verify the original result and manifest without solving."""
function from_json(::Type{RunRecord},raw_result,raw_manifest;experiment::Experiment,expected_manifest_sha256=nothing)
    _read_record(raw_result,raw_manifest;experiment,expected_manifest_sha256)
end

function _backend_record(settings,trajectory)
    spec = _ode_spec(settings)
    versions = Dict(Execution._backend_versions())
    options = Results._julia_options(spec.time_grid)
    options["maxiters"] = _iteration_budget(settings)
    options["jacobian"] = "state_dependent_exact_inplace"
    Dict("profile"=>JULIA_PROFILE,
         "solver"=>Dict("name"=>"SciMLBase.solve","method"=>spec.method,"options"=>options),
         "environment"=>Dict("julia_version"=>versions["julia"],
             "scimlbase_version"=>versions["SciMLBase"], "ordinarydiffeqtsit5_version"=>versions["OrdinaryDiffEqTsit5"],
             "ordinarydiffeqrosenbrock_version"=>versions["OrdinaryDiffEqRosenbrock"],"json_version"=>string(pkgversion(JSON))),
         "evaluations"=>Dict("njev"=>trajectory.njev,"nw"=>trajectory.nw))
end

function _capture(experiment,settings;build_id=nothing,compile=compile_experiment,solve=solve_ode)
    _need(build_id === nothing || build_id isa String && !isempty(build_id) && isvalid(build_id),
          "SCHEMA","/producer/build_id")
    start_wall,start_ns = Results._utc_now(),time_ns()
    fir = compile(experiment)
    trajectory = solve(fir,settings)
    spec = _ode_spec(settings)
    fir_digest = trajectory.fir_digest
    result = Dict{String,Any}("kind"=>"ODEResult","schema_version"=>VERSION_P10,"fir_digest"=>fir_digest,
        "time_unit"=>"s","times"=>trajectory.times,"state_values"=>trajectory.state_values,
        "observable_values"=>trajectory.observable_values)
    merge!(result,_result_metadata(normalized_model(fir)))
    result_text = _emit(result)
    checksum = _sha(result_text)
    finish_ns,finish_wall = time_ns(),Results._utc_now()
    manifest = Dict{String,Any}("kind"=>"RunManifest","schema_version"=>VERSION_P10,"status"=>"success",
        "repeatability"=>"bounded_numerical_agreement",
        "sources"=>Dict("design"=>_source_reference(experiment.design),"experiment"=>_source_reference(experiment)),
        "fir"=>_fir_reference(fir_digest),"execution"=>Dict("profile"=>"ode","time_grid"=>spec.time_grid,
            "rtol"=>spec.rtol,"atol"=>spec.atol,"max_step"=>spec.max_step,"max_nfev"=>spec.max_nfev),
        "randomness"=>Dict("rng"=>"none","seed"=>nothing),"evaluations"=>Dict("nfev"=>trajectory.nfev),
        "timing"=>Dict("started_at_utc"=>Results._wall_text(start_wall),"finished_at_utc"=>Results._wall_text(finish_wall),
            "elapsed_seconds"=>Float64(finish_ns-start_ns)/1e9),
        "integration"=>(iszero(last(spec.time_grid)) ? "skipped_zero_grid" : "performed"),
        "output"=>Dict("schema_version"=>VERSION_P10,"media_type"=>"application/json","encoding"=>"utf-8","sha256"=>checksum),
        "producer"=>Dict("name"=>"Fenix","version"=>string(pkgversion(parentmodule(@__MODULE__))),"build_id"=>build_id),
        "backend"=>_backend_record(settings,trajectory))
    _record(result_text,_emit(manifest),experiment,fir)
end

"""Compile and solve once, then validate and capture the transport record."""
run_experiment(experiment::Experiment,spec::_ExecutionSpec;build_id=nothing) = _capture(experiment,spec;build_id)
