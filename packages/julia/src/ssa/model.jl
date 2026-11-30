function _header!(value)
    _equal(value["schema_version"], VERSION, "capability")
    _id(value["id"])
    value["revision"] = _integer(value["revision"], 1)
    value
end
function _reference!(value)
    checked = _object(value, "schema_version id revision digest")
    _digest(checked["digest"])
    _header!(checked)
end
function _compartment!(value)
    checked = _object(value, "volume unit")
    _equal(checked["unit"], "L")
    checked["volume"] isa Dict && _fail("compartment volume must be a fixed scalar", "capability")
    checked["volume"] = _number(checked["volume"]; positive=true)
end
function _dual(value)
    checked = _object(value, "ode ssa")
    checked["ssa"] === true || _fail("P05 SSA capability required", "capability")
    checked["ode"] isa Bool || _fail("ODE capability must be boolean")
    checked["ode"]
end
function _states!(value; fir)
    rows = _array(value)
    for item in rows
        row = _object(item, fir ? "id unit initial_count" : "id unit")
        _id(row["id"])
        _equal(row["unit"], "molecule")
        if fir
            row["initial_count"] = _integer(row["initial_count"])
        end
    end
    _index(rows, "id"; nonempty=true)
end
function _rates!(value; units, values)
    rows = _array(value)
    fields = "id" * (units ? " unit" : "") * (values ? " value" : "")
    for item in rows
        row = _object(item, fields)
        _id(row["id"])
        if units
            row["unit"] in ("events/s", "1/s") || _fail("unsupported microscopic rate unit")
        end
        if values
            row["value"] = _number(row["value"])
        end
    end
    _index(rows, "id"; nonempty=true)
end
function _counts!(value, lo, hi; nonempty=false, channel=false, addition=false)
    rows = _array(value)
    for item in rows
        row = _object(item, "state count")
        _id(row["state"])
        row["count"] = _integer(row["count"], addition ? -MAX_COUNT : lo, channel ? MAX_COUNT : hi)
        if addition && row["count"] < 0
            _fail("scheduled removals are ineligible", "capability")
        end
        row["count"] >= lo || _fail("expected a positive count addition")
        if channel && row["count"] != 1
            _fail("only unit reaction multiplicity is eligible", "capability")
        end
    end
    _index(rows, "state"; nonempty)
end
function _weights!(value, key, weight)
    rows = _array(value)
    for item in rows
        row = _object(item, key * " " * weight)
        _id(row[key])
        row[weight] = _integer(row[weight], -1, 1)
        row[weight] != 0 || _fail("zero stoichiometric term", "source-identity")
    end
    _ordered(_index(rows, key))
end
function _geometry(row, dual)
    updates = Dict{String,Any}[]
    for (field, sign) in (("reactants", -1), ("products", 1))
        for term in row[field]
            push!(updates, Dict("state" => term["state"], "delta" => sign))
        end
    end
    sort!(updates; by=term -> term["state"])
    flux = if dual
        expr = Dict("parameter" => row["microscopic_rate"])
        isempty(row["reactants"]) || (expr["state"] = only(row["reactants"])["state"])
        expr
    else
        nothing
    end
    updates, flux
end
function _reactions!(value, states, rates; fir, dual)
    rows = _array(value)
    used = Set{String}()
    fields = "id reactants products microscopic_rate" * (fir ? " updates deterministic_flux" : "")
    for item in rows
        row = _object(item, fields)
        _id(row["id"])
        reactants = _counts!(row["reactants"], 1, 1; channel=true)
        products = _counts!(row["products"], 1, 1; channel=true)
        max(length(reactants), length(products)) == 1 && isempty(intersect(keys(reactants), keys(products))) ||
            _fail("only source, sink and distinct-state conversion channels are eligible", "capability")
        all(state -> haskey(states, state), union(keys(reactants), keys(products))) ||
            _fail("reaction refers to undeclared state", "source-identity")
        row["microscopic_rate"] isa Dict && _fail("hazards require a microscopic parameter ID", "capability")
        key = _id(row["microscopic_rate"])
        haskey(rates, key) || _fail("reaction refers to undeclared rate", "source-identity")
        _equal(rates[key]["unit"], isempty(reactants) ? "events/s" : "1/s", "source-identity")
        push!(used, key)
        if fir
            updates, flux = _geometry(row, dual)
            _equal(_weights!(row["updates"], "state", "delta"), updates, "source-identity")
            _equal(row["deterministic_flux"], flux, "source-identity")
            row["updates"] = updates
        end
    end
    used == keys(rates) || _fail("microscopic rate declarations lack exact role coverage", "source-identity")
    _index(rows, "id"; nonempty=true)
end
function _observables(value)
    rows = _array(value)
    for item in rows
        row = _object(item, "id state")
        _id(row["id"])
        _id(row["state"])
    end
    _index(rows, "id")
end
function _schedule!(value; normalize=false)
    rows = _array(value)
    for item in rows
        if item isa Dict && haskey(item, "time") && (haskey(item, "set_counts") || haskey(item, "removals"))
            _fail("only scheduled count additions are eligible", "capability")
        end
        row = _object(item, "time additions")
        row["time"] = _number(row["time"]; positive=true)
        additions = _counts!(row["additions"], 1, MAX_COUNT; nonempty=true, addition=true)
        if normalize
            row["additions"] = _ordered(additions)
        end
    end
    _index(rows, "time")
end
function _design!(value)
    row = _header!(_object(value, "kind schema_version id revision compartment states parameters reactions capabilities"))
    _equal(row["kind"], "Design")
    _compartment!(row["compartment"])
    states = _states!(row["states"]; fir=false)
    rates = _rates!(row["parameters"]; units=true, values=false)
    _reactions!(row["reactions"], states, rates; fir=false, dual=_dual(row["capabilities"]))
    row
end
function _experiment!(value)
    row = _header!(_object(value, "kind schema_version id revision design parameters initial_counts observables interventions"))
    _equal(row["kind"], "Experiment")
    _reference!(row["design"])
    _rates!(row["parameters"]; units=false, values=true)
    _counts!(row["initial_counts"], 0, MAX_COUNT; nonempty=true)
    _observables(row["observables"])
    _schedule!(row["interventions"])
    row
end
function _equations(states, reactions)
    terms = Dict(state["id"] => Dict{String,Any}[] for state in states)
    for reaction in reactions, update in reaction["updates"]
        push!(terms[update["state"]], Dict("reaction" => reaction["id"], "weight" => update["delta"]))
    end
    [Dict("state" => state["id"], "terms" => terms[state["id"]]) for state in states]
end
function _model!(value)
    row = _object(value, "schema_version time_unit compartment states parameters reactions equations observables interventions capabilities")
    _equal(row["schema_version"], VERSION, "capability")
    _equal(row["time_unit"], "s")
    _compartment!(row["compartment"])
    dual = _dual(row["capabilities"])
    states = _states!(row["states"]; fir=true)
    rates = _rates!(row["parameters"]; units=true, values=true)
    channels = _reactions!(row["reactions"], states, rates; fir=true, dual)
    obs = _observables(row["observables"])
    schedule = _schedule!(row["interventions"]; normalize=true)
    if dual && !isempty(schedule)
        _fail("dual FIR cannot carry interventions", "capability")
    end
    for term in values(obs)
        haskey(states, term["state"]) || _fail("observable state undeclared", "source-identity")
    end
    for entry in values(schedule), term in entry["additions"]
        haskey(states, term["state"]) || _fail("addition state undeclared", "source-identity")
    end
    for (field, table) in (("states", states), ("parameters", rates), ("reactions", channels),
                            ("observables", obs), ("interventions", schedule))
        row[field] = _ordered(table)
    end
    equations = _array(row["equations"])
    for item in equations
        eq = _object(item, "state terms")
        _id(eq["state"])
        eq["terms"] = _weights!(eq["terms"], "reaction", "weight")
    end
    expected = dual ? _equations(row["states"], row["reactions"]) : []
    _equal(_ordered(_index(equations, "state")), expected, "source-identity")
    row["equations"] = expected
    row
end

abstract type Source end
struct Design <: Source
    canonical::String
    digest::String
    Design(checked, ::Val{:checked}) = (raw = _jcs(checked); new(raw, _sha(raw)))
end
struct Experiment <: Source
    canonical::String
    digest::String
    Experiment(checked, ::Val{:checked}) = (raw = _jcs(checked); new(raw, _sha(raw)))
end
digest(source::Source) = source.digest
content(source::Source) = _snapshot(_parse(source.canonical))
function reference(source::Source)
    row = content(source)
    Dict{String,Any}("schema_version" => VERSION, "id" => row["id"],
                     "revision" => row["revision"], "digest" => digest(source))
end
to_json(source::Source) = "{\"content\":" * source.canonical * ",\"digest\":\"" * digest(source) * "\"}"
Design(value::AbstractDict) = Design(_design!(_parse(_emit(value))), Val(:checked))
function Experiment(value::AbstractDict, design::Design)
    experiment = Experiment(_experiment!(_parse(_emit(value))), Val(:checked))
    _project(design, experiment)
    experiment
end
function read_design(raw)
    envelope = _object(_parse(raw), "content digest")
    value = Design(_design!(envelope["content"]), Val(:checked))
    _equal(_digest(envelope["digest"]), digest(value), "source-identity")
    value
end
function read_experiment(raw, design::Design)
    envelope = _object(_parse(raw), "content digest")
    value = Experiment(_experiment!(envelope["content"]), Val(:checked))
    _equal(_digest(envelope["digest"]), digest(value), "source-identity")
    _project(design, value)
    value
end
function _project(design, experiment)
    d, e = content(design), content(experiment)
    _equal(e["design"], reference(design), "source-identity")
    counts = Dict(row["state"] => row["count"] for row in e["initial_counts"])
    rates = Dict(row["id"] => row["value"] for row in e["parameters"])
    Set(row["id"] for row in d["states"]) == keys(counts) &&
        Set(row["id"] for row in d["parameters"]) == keys(rates) ||
        _fail("assignments must exactly cover Design declarations", "source-identity")
    states = sort!([merge(row, Dict("initial_count" => counts[row["id"]])) for row in d["states"]]; by=row -> row["id"])
    reactions = sort!(d["reactions"]; by=row -> row["id"])
    dual = d["capabilities"]["ode"]
    for row in reactions
        row["updates"], row["deterministic_flux"] = _geometry(row, dual)
    end
    _model!(Dict{String,Any}("schema_version" => VERSION, "time_unit" => "s",
        "compartment" => d["compartment"], "states" => states,
        "parameters" => [merge(row, Dict("value" => rates[row["id"]])) for row in d["parameters"]],
        "reactions" => reactions, "equations" => dual ? _equations(states, reactions) : [],
        "observables" => e["observables"], "interventions" => e["interventions"],
        "capabilities" => d["capabilities"]))
end
struct FIR
    identity::String
    digest::String
    provenance::Union{Nothing,String}
    function FIR(model, sources, ::Val{:checked})
        identity = _jcs(Dict("domain" => "fenix.fir", "canonicalization_version" => VERSION, "model" => model))
        new(identity, _sha(identity), sources === nothing ? nothing : _jcs(sources))
    end
end
digest(fir::FIR) = fir.digest
identity_bytes(fir::FIR) = Vector{UInt8}(codeunits(fir.identity))
_model_snapshot(fir) = _snapshot(_parse(fir.identity))["model"]
_sources(fir) = fir.provenance === nothing ? nothing : _snapshot(_parse(fir.provenance))
to_dict(fir::FIR) = Dict("model" => _model_snapshot(fir), "provenance" => _sources(fir))
to_json(fir::FIR) = _emit(to_dict(fir))
compile_experiment(design::Design, experiment::Experiment) =
    FIR(_project(design, experiment), Dict("design" => reference(design), "experiment" => reference(experiment)), Val(:checked))

"""
Validate FIR mathematics and the shape of any declared producer references.

Supply both source documents to verify exact producer correspondence. An
expected digest checks only the canonical mathematical identity.
"""
function read_fir(raw; design=nothing, experiment=nothing, expected_digest=nothing)
    value = _parse(raw)
    if value isa Dict && get(value, "model", nothing) isa Dict
        version = get(value["model"], "schema_version", nothing)
        version isa String && _equal(version, VERSION, "capability")
    end
    envelope = _object(value, "model provenance")
    model = _model!(envelope["model"])
    sources = envelope["provenance"]
    if sources !== nothing
        for item in values(_object(sources, "design experiment"))
            _reference!(item)
        end
    end
    fir = FIR(model, sources, Val(:checked))
    if design !== nothing || experiment !== nothing
        design isa Design && experiment isa Experiment ||
            _fail("require both committed sources", "source-identity")
        _match_fir(fir, compile_experiment(design, experiment))
    end
    if expected_digest !== nothing
        _equal(digest(fir), _digest(expected_digest), "source-identity")
    end
    fir
end

function _match_fir(fir, expected)
    _equal(fir.identity, expected.identity, "source-identity")
    _equal(fir.provenance, expected.provenance, "source-identity")
end
