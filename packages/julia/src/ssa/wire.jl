const VERSION = "0.4.0"
const RECORD_VERSION = "0.1.0"
const MAX_COUNT = Int64(2)^53 - 1
const PROFILE = "julia-direct-ssa/0.1.0"
const PROFILES = (PROFILE, "python-direct-ssa/0.1.0")
const STREAM = "fenix.p05.philox4x32-10.v1"
const RawJSON = Union{String,Vector{UInt8}}

struct SSAError <: Exception
    category::String
    message::String
    replicate::Union{Nothing,Int64}
    last_clock::Union{Nothing,Float64}
    applied_events::Union{Nothing,UInt64}
end
Base.showerror(io::IO, error::SSAError) = print(io, error.category, ": ", error.message)
_fail(message, category="input") = throw(SSAError(category, message, nothing, nothing, nothing))

function _parse(raw)
    raw isa RawJSON || _fail("require UTF-8 JSON text or bytes")
    try
        BioIR._parse_json_tokens(raw)
    catch error
        error isa Union{BioIR.BioIRValidationError,StackOverflowError} || rethrow()
        _fail(sprint(showerror, error))
    end
end
_emit(value) = Results._emit(value)
_jcs(value) = String(BioIR.canonical_bytes(value))
_sha(value) = bytes2hex(sha256(value))

function _object(value, keys)
    value isa Dict{String,Any} && Set(Base.keys(value)) == Set(split(keys)) ||
        _fail("expected object with fields: " * keys)
    value
end
_array(value) = value isa Vector ? value : _fail("expected array")
function _text(value, pattern)
    value isa String && occursin(pattern, value) || _fail("invalid text")
    value
end
_id(value) = _text(value, r"\A[A-Za-z][A-Za-z0-9_-]{0,63}\z")
_digest(value) = _text(value, r"\A[0-9a-f]{64}\z")
function _equal(value, expected, category="input")
    value == expected || _fail("expected matching validated value", category)
    nothing
end
function _integer(value, lo=0, hi=MAX_COUNT; T=Int64)
    if value isa BioIR._JSONNumberToken
        occursin(r"\A(0|-?[1-9][0-9]{0,19})\z", value.raw) || _fail("expected integer token")
        value = tryparse(T, value.raw)
    end
    value isa Integer && !(value isa Bool) && lo <= value <= hi ||
        _fail("exact integer outside range")
    T(value)
end
function _number(value; positive=false)
    x = if value isa BioIR._JSONNumberToken
        try
            BioIR._json_binary64(value.raw, "")
        catch error
            error isa BioIR.BioIRValidationError || rethrow()
            _fail(sprint(showerror, error))
        end
    elseif value isa Union{Integer,Float64} && !(value isa Bool)
        Float64(value)
    else
        _fail("expected binary64 number")
    end
    isfinite(x) && x >= 0 && (!positive || x > 0) || _fail("binary64 value outside range")
    x
end
function _index(rows, key; nonempty=false)
    result = Dict(row[key] => row for row in rows)
    length(result) == length(rows) && (!nonempty || !isempty(rows)) ||
        _fail("missing or duplicate " * key * " entries")
    result
end
_ordered(table) = [table[key] for key in sort!(collect(keys(table)))]

# Decode only already-validated immutable snapshots. Canonical text can contain
# binary64 values whose decimal expansion falls outside P01's integer range.
function _snapshot(value)
    if value isa BioIR._JSONNumberToken
        integer = tryparse(Int64, value.raw)
        return integer === nothing || !(-MAX_COUNT <= integer <= MAX_COUNT) ? BioIR._json_binary64(value.raw, "") : integer
    elseif value isa Dict
        return Dict{String,Any}(key => _snapshot(item) for (key, item) in value)
    elseif value isa Vector
        return map(_snapshot, value)
    end
    value
end
