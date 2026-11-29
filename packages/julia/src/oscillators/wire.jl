struct ValidationError <: Exception
    category::String
    path::String
end
Base.showerror(io::IO, error::ValidationError) = print(io, error.category, " at ", error.path)

const VERSION_P10 = "0.3.0"
const SINGLE = "repressilator.single_cell.v1"
const COMMUNITY = "repressilator.three_strain.v1"
const PYTHON_PROFILE = "python-scipy-oscillator-ode/0.1.0"
const JULIA_PROFILE = "julia-sciml-oscillator-ode/0.1.0"
const MAX_ITERS = 1_000_000
const CONTRACTS = Dict(name => JSON.parsefile(joinpath(@__DIR__, "schemas",
                               "$name-oscillator.schema.json"))
                       for name in ("bioir", "fir", "ode-result", "run-manifest"))

_need(ok, category, path) = ok || throw(ValidationError(category, path))
_pointer(path, key) = BioIR._json_pointer(path, key)
_sha(value) = bytes2hex(sha256(value))
# Chunk the UTF-8 bytes through SHA's IO path to avoid large CodeUnits copies
# for full-horizon result documents.
_sha(value::String) = bytes2hex(sha256(IOBuffer(value)))
_bits(a::Float64, b::Float64) = reinterpret(UInt64, a) == reinterpret(UInt64, b)
_text(raw::String) = raw
_text(raw::Vector{UInt8}) = String(copy(raw))
_emit(value) = Results._emit(value)
_equal(a,b) = Community._equal(a,b)
_utf16(value) = Tuple(transcode(UInt16, value))

function _decode(raw, policy)
    try
        _numbers(BioIR._parse_json_with_policy(raw, :community_tokens), policy, "")
    catch error
        error isa BioIR.BioIRValidationError || rethrow()
        throw(ValidationError(error.category, error.path))
    end
end

function _numbers(value, policy, path)
    exact = (policy === :source && occursin(r"^/content/populations/[0-9]+/value$", path)) ||
            (policy === :manifest && (path in ("/execution/max_nfev", "/evaluations/nfev",
                "/backend/solver/options/maxiters", "/sources/design/revision", "/sources/experiment/revision") ||
                startswith(path, "/backend/evaluations/")))
    token = value isa BioIR._JSONNumberToken
    integer_token = token && !occursin(r"[.eE]", value.raw)
    exact && _need(integer_token, "INTEGER_TOKEN", path)
    if token
        if policy === :source && integer_token
            integer = tryparse(Int64, value.raw)
            _need(integer !== nothing && -BioIR.MAX_INTEGER <= integer <= BioIR.MAX_INTEGER,
                  "INTEGER_RANGE", path)
            return value.raw == "-0" ? -0.0 : integer
        end
        return exact ? parse(BigInt, value.raw) : BioIR._json_binary64(value.raw, path)
    elseif value isa AbstractDict
        return Dict{String,Any}(key => _numbers(item, policy, _pointer(path, key)) for (key,item) in value)
    elseif value isa AbstractVector
        return Any[_numbers(item, policy, _pointer(path, i-1)) for (i,item) in enumerate(value)]
    end
    value
end

function _schema(root, schema, value, path="")
    try
        Community._validate(root, schema, value, path)
    catch error
        error isa Community.ValidationError || rethrow()
        throw(ValidationError(error.category, error.path))
    end
end

function _dispatch(value, key, expected, path)
    _need(value isa AbstractDict && haskey(value,key), "SCHEMA", path)
    _need(value[key] == expected, "UNSUPPORTED_VERSION", _pointer(path,key))
end

function _template(value, path)
    _need(value isa AbstractDict && haskey(value,"template"), "SCHEMA", path)
    template = value["template"]
    _need(template in (SINGLE,COMMUNITY), "UNSUPPORTED_TEMPLATE", _pointer(path,"template"))
    template
end

function _source_schema(value, kind, template)
    root = CONTRACTS["bioir"]
    envelope = copy(root)
    envelope["properties"] = copy(root["properties"])
    branches = root["properties"]["content"]["oneOf"]
    content_schema = copy(branches[kind == "Design" ? (template == SINGLE ? 1 : 2) : 3])
    if kind == "Experiment"
        fields = copy(content_schema["properties"])
        for key in ("populations","parameters","initial_counts")
            # Choose the provided Design's template before validating assignments.
            fields[key] = fields[key]["oneOf"][template == SINGLE ? 1 : 2]
        end
        content_schema["properties"] = fields
    end
    envelope["properties"]["content"] = content_schema
    _schema(root, envelope, value)
end

_fir_branch(template) = CONTRACTS["fir"]["oneOf"][template == SINGLE ? 1 : 2]
_model_fields(template) = _fir_branch(template)["properties"]["model"]["properties"]

function _fir_schema(value)
    _dispatch(value, "canonicalization_version", VERSION_P10, "")
    model = get(value,"model",nothing)
    _dispatch(model, "schema_version", VERSION_P10, "/model")
    branch = _fir_branch(_template(model,"/model"))
    try
        _schema(branch,branch,value)
    catch error
        error isa ValidationError || rethrow()
        # Report invalid template terms at their finite collection's scope.
        for path in ("/model/reactions","/model/equations")
            startswith(error.path,path*"/") && throw(ValidationError(error.category,path))
        end
        rethrow()
    end
end

function _manifest_schema(value)
    root = CONTRACTS["run-manifest"]
    _dispatch(value, "schema_version", VERSION_P10, "")
    backend = get(value,"backend",nothing)
    _need(backend isa AbstractDict && haskey(backend,"profile"), "SCHEMA", "/backend")
    profile_schema = if backend["profile"] == PYTHON_PROFILE
        "pythonScipyODE"
    elseif backend["profile"] == JULIA_PROFILE
        "juliaScimlODE"
    else
        throw(ValidationError("UNSUPPORTED_PROFILE","/backend/profile"))
    end
    for (name,keys) in (("fir",("schema_version","canonicalization_version")), ("output",("schema_version",)))
        for field in keys
            _dispatch(get(value,name,nothing),field,VERSION_P10,"/$name")
        end
    end
    sources = get(value,"sources",nothing)
    _need(sources isa AbstractDict,"SCHEMA","/sources")
    for key in ("experiment","design")
        _dispatch(get(sources,key,nothing),"schema_version",VERSION_P10,"/sources/$key")
    end
    selected = copy(root)
    selected["properties"] = merge(root["properties"],Dict("backend"=>root["definitions"][profile_schema]))
    _schema(root, selected, value)
end

function _unique(items, key, path)
    _need(allunique(item[key] for item in items), "DUPLICATE_ID", path)
end

function _cover(items, required, category, path)
    _need(length(items) == length(required) && Set(items) == Set(required), category, path)
end
