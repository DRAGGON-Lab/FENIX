"""Validated 0.3.0 mathematical FIR with optional producer provenance."""
struct FIR
    text::String
    FIR(::_Verified,text) = new(text)
end

to_json(fir::FIR) = fir.text
to_dict(fir::FIR) = _decode(fir.text,:fir)

const MODEL_FIELDS = (("states","id"),("parameters","id"),("reactions","id"),
                      ("equations","state"),("observables","id"))
const MAP_FIELDS = (("owners","fir_owner","geometry"),("states","fir_state","states"),
                    ("parameters","fir_parameter","parameters"),("reactions","fir_reaction","reactions"))

function _validate_fir(value)
    _fir_schema(value)
    model,provenance = value["model"],value["provenance"]
    for (name,key) in MODEL_FIELDS
        _unique(model[name],key,"/model/$name")
    end
    for (name,specs) in (("states",_state_specs(model["template"])),("parameters",_parameter_specs(model["template"])))
        _cover([item["id"] for item in model[name]],[_role_key(spec,"id") for spec in specs],
               "ROLE_COVERAGE","/model/$name")
    end
    if provenance !== nothing
        mapping = provenance["symbol_map"]
        for (name,key,field) in MAP_FIELDS
            expected = name == "owners" ? keys(model[field]) : [item["id"] for item in model[field]]
            _cover([item[key] for item in mapping[name]],expected,"ROLE_COVERAGE","/provenance/symbol_map/$name")
        end
    end
    nothing
end

function _normalize(model)
    for (key,field) in MODEL_FIELDS
        sort!(model[key];by=item -> _utf16(item[field]))
    end
    sort!(model["assumptions"];by=_utf16)
    model
end

"""Return a fresh normalized model, without provenance."""
normalized_model(fir::FIR) = _normalize(to_dict(fir)["model"])

"""Return JCS bytes of the normalized model."""
model_bytes(fir::FIR) = BioIR.canonical_bytes(normalized_model(fir))

"""Return JCS bytes of the domain/version/model identity wrapper."""
identity_bytes(fir::FIR) = BioIR.canonical_bytes(Dict("domain"=>"fenix.fir",
    "canonicalization_version"=>VERSION_P10,"model"=>normalized_model(fir)))
digest(fir::FIR) = _sha(identity_bytes(fir))

function _check_producer(value,expected)
    actual_model = _normalize(value["model"])
    expected_model = _normalize(expected["model"])
    for (key,item) in expected_model
        _need(_equal(item,actual_model[key]),"SOURCE_CORRESPONDENCE","/model/$key")
    end
    actual, required = value["provenance"],expected["provenance"]
    _need(actual !== nothing,"SOURCE_CORRESPONDENCE","/provenance")
    for key in ("design","experiment")
        _need(_equal(actual[key],required[key]),"SOURCE_CORRESPONDENCE","/provenance/$key")
    end
    for (name,key,_) in MAP_FIELDS
        entries(map) = Dict(item[key]=>item for item in map["symbol_map"][name])
        _need(_equal(entries(actual),entries(required)),"SOURCE_CORRESPONDENCE","/provenance/symbol_map/$name")
    end
end

"""Validate standalone FIR, or additionally verify all producer bindings when an Experiment is supplied."""
function from_json(::Type{FIR},raw;experiment::Union{Experiment,Nothing}=nothing)
    text = _text(raw)
    value = _decode(text,:fir)
    _validate_fir(value)
    experiment === nothing || _check_producer(value,to_dict(compile_experiment(experiment)))
    FIR(_Verified(),text)
end

function _produce(experiment)
    design = experiment.design
    design_content = _source(design.text,"Design",nothing)
    bindings = _design_bindings(design_content)
    _, resolved = _experiment_source(experiment.text,design,bindings,nothing)
    template = design_content["template"]
    fields = _model_fields(template)
    model = Dict{String,Any}(key=>fields[key]["const"] for key in ("schema_version","template","time_unit","capabilities"))
    model["geometry"] = Dict(o["role"]=>o["volume"] for o in design_content["owners"])
    model["populations"] = resolved.population_values
    model["parameters"] = resolved.parameter_values
    states = Dict{String,Any}()
    for schema in _state_specs(template)
        role = _role_key(schema,"id")
        state = Dict{String,Any}(key=>_role_key(schema,key) for key in ("id","owner","quantity","scope","unit"))
        state["initial"] = resolved.initial_values[role]
        states[role] = state
    end
    model["states"] = collect(values(states))
    model["observables"] = [Dict("id"=>id,"state"=>role,
        (key=>states[role][key] for key in ("owner","scope","unit"))...) for (id,role) in resolved.observable_values]
    for key in ("reactions","equations","assumptions")
        model[key] = deepcopy(fields[key]["items"]["enum"])
    end
    symbol_map = Dict(
        "owners"=>[Dict("fir_owner"=>role,"source_owner"=>id) for (id,role) in bindings.owners],
        "states"=>[Dict("fir_state"=>role,"source_endpoint"=>endpoint) for (role,endpoint) in bindings.amounts],
        "parameters"=>[Dict("fir_parameter"=>p["role"],"source_parameter"=>id) for (id,p) in bindings.declarations],
        "reactions"=>collect(values(bindings.reactions)))
    provenance = Dict("design"=>_source_reference(design),"experiment"=>_source_reference(experiment),"symbol_map"=>symbol_map)
    Dict("model"=>_normalize(model),"canonicalization_version"=>VERSION_P10,"provenance"=>provenance)
end

"""Derive a verified FIR and source map from the exact committed Design and Experiment."""
compile_experiment(experiment::Experiment) = from_json(FIR,_emit(_produce(experiment)))
