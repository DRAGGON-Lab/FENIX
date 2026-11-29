struct _Verified end

"""Immutable P10 Design envelope with a verified P01 content digest."""
struct Design
    text::String
    Design(::_Verified,text) = new(text)
end

"""Immutable P10 Experiment and its exact supplied Design revision."""
struct Experiment
    text::String
    design::Design
    Experiment(::_Verified,text,design) = new(text,design)
end

to_json(doc::Union{Design,Experiment}) = doc.text
to_dict(doc::Union{Design,Experiment}) = _decode(doc.text, :source)
digest(doc::Union{Design,Experiment}) = to_dict(doc)["digest"]
_content_digest(content) = _sha(BioIR.canonical_bytes(content))
_source_reference(doc) = merge(reference(doc),Dict("schema_version"=>VERSION_P10))

function reference(doc::Union{Design,Experiment})
    data = to_dict(doc)
    content = data["content"]
    Dict("id"=>content["id"], "revision"=>Int(content["revision"]), "digest"=>data["digest"])
end

const PREVIOUS_GATE = (3,1,2)
const GATE_ROLES = (("basal","b","basal"), ("induced","h","repressed"),
                    ("mrna_decay","gm","mrna_decay"), ("translation","beta","translation"),
                    ("protein_decay","gp","protein_decay"), ("threshold","K",nothing),
                    ("hill_n","n",nothing))
_state_specs(template) = _model_fields(template)["states"]["items"]["oneOf"]
_parameter_specs(template) = _model_fields(template)["parameters"]["items"]["oneOf"]
_role_key(schema, field) = schema["properties"][field]["const"]

_endpoint_key(endpoint) = (endpoint["owner"],endpoint["species"],endpoint["port"])

function _port_kinds(role, template)
    kinds = ["molecular_count"]
    if template == SINGLE
        startswith(role,"p") && push!(kinds,"density_out")
    elseif startswith(role,"a")
        append!(kinds,("density_out","transport_out","transport_in"))
    elseif startswith(role,"e")
        append!(kinds,("transport_out","transport_in"))
    end
    kinds
end

function _addresses(content, state_specs)
    owners = content["owners"]
    _unique(owners,"id","/content/owners")
    expected_owners = Set(_role_key(spec,"owner") for spec in state_specs)
    _cover([o["role"] for o in owners],expected_owners,"ROLE_COVERAGE","/content/owners")
    addresses = Dict{NTuple{3,String},Tuple{String,String}}()
    amounts = Dict{String,Dict{String,String}}()
    for (i,owner) in enumerate(owners)
        species = owner["species"]
        path = "/content/owners/$(i-1)/species"
        _unique(species,"id",path)
        expected = [_role_key(spec,"id") for spec in state_specs if _role_key(spec,"owner") == owner["role"]]
        _cover([s["role"] for s in species],expected,"ROLE_COVERAGE",path)
        for (j,item) in enumerate(species)
            ports = item["ports"]
            port_path = "$path/$(j-1)/ports"
            _unique(ports,"id",port_path)
            role = item["role"]
            _cover([port["kind"] for port in ports],_port_kinds(role,content["template"]),"PORT_KINDS",port_path)
            for port in ports
                key = (owner["id"],item["id"],port["id"])
                addresses[key] = (role,port["kind"])
                if port["kind"] == "molecular_count"
                    amounts[role] = Dict("owner"=>key[1],"species"=>key[2],"port"=>key[3])
                end
            end
        end
    end
    (; addresses, amounts, owners=Dict(owner["id"]=>owner["role"] for owner in owners))
end

function _endpoint(addresses, endpoint, kind, path)
    entry = get(addresses,_endpoint_key(endpoint),nothing)
    _need(entry !== nothing && entry[2] == kind,"BINDINGS",path)
    entry[1]
end

function _reaction_bindings(content, addresses, parameter_roles, template)
    reactions = Dict{String,Dict{String,String}}()
    function bind(reaction,collection,item,role)
        path = "/content/$collection"
        _need(!haskey(reactions,reaction),"BINDINGS",path)
        reactions[reaction] = Dict("fir_reaction"=>reaction,"source_collection"=>collection,
                                   "source_function"=>item["id"],"source_role"=>role)
    end
    parameter(item) = get(parameter_roles,item,nothing)
    endpoint(item,key,kind,path) = _endpoint(addresses,item[key],kind,path)
    for collection in ("gates","signal_synthesis","signal_losses","transport")
        _unique(content[collection],"id","/content/$collection")
    end
    path = "/content/gates"
    _cover([gate["role"] for gate in content["gates"]],["g1","g2","g3"],"BINDINGS",path)
    for gate in content["gates"]
        i = parse(Int,last(gate["role"],1))
        prev = PREVIOUS_GATE[i]
        sensor = template == SINGLE ? "p$prev" : "a$i$prev"
        _need(endpoint(gate,"transcript","molecular_count",path) == "m$i" &&
              endpoint(gate,"protein","molecular_count",path) == "p$i" &&
              endpoint(gate,"sensor","density_out",path) == sensor,"BINDINGS",path)
        for (role,prefix,reaction) in GATE_ROLES
            _need(parameter(gate["parameters"][role]) == "$prefix$i","BINDINGS",path)
            reaction === nothing || bind("$reaction$i","gates",gate,role)
        end
    end
    path = "/content/signal_synthesis"
    for item in content["signal_synthesis"]
        catalyst = endpoint(item,"catalyst","molecular_count",path)
        k = last(catalyst,1)
        _need(catalyst == "p$k" && parameter(item["rate"]) == "sigma$k" &&
              endpoint(item,"target","molecular_count",path) == "a$k$k","BINDINGS",path)
        bind("synthesis$k","signal_synthesis",item,"synthesis")
    end
    path = "/content/signal_losses"
    for item in content["signal_losses"]
        target = endpoint(item,"target","molecular_count",path)
        if startswith(target,"a")
            parameter_id, reaction = "ga"*target[2:end], "signal_decay"*target[2:end]
        else
            _need(startswith(target,"e"),"BINDINGS",path)
            parameter_id, reaction = "ge"*target[2:end], "medium_decay"*target[2:end]
        end
        _need(parameter(item["rate"]) == parameter_id,"BINDINGS",path)
        bind(reaction,"signal_losses",item,"loss")
    end
    path = "/content/transport"
    for item in content["transport"]
        source = endpoint(item,"source","transport_out",path)
        target = endpoint(item,"target","transport_in",path)
        export_edge = startswith(source,"a")
        inside, outside = export_edge ? (source,target) : (target,source)
        _need(startswith(inside,"a") && outside == "e"*last(inside,1),"BINDINGS",path)
        prefix, role = export_edge ? ("out","export") : ("in","import")
        indices = inside[2:end]
        _need(parameter(item["rate"]) == prefix*indices,"BINDINGS",path)
        bind(role*indices,"transport",item,role)
    end
    required = [r["id"] for r in _model_fields(template)["reactions"]["items"]["enum"]]
    _cover(collect(keys(reactions)),required,"BINDINGS","/content")
    reactions
end

function _design_bindings(content)
    template = content["template"]
    endpoints = _addresses(content,_state_specs(template))
    parameters = content["parameters"]
    _unique(parameters,"id","/content/parameters")
    specs = _parameter_specs(template)
    _cover([p["role"] for p in parameters],[_role_key(s,"id") for s in specs],"ROLE_COVERAGE","/content/parameters")
    declarations = Dict(p["id"]=>p for p in parameters)
    reactions = _reaction_bindings(content,endpoints.addresses,Dict(id=>p["role"] for (id,p) in declarations),template)
    (; endpoints..., declarations, reactions)
end

function _experiment_bindings(content, bindings)
    path = "/content/populations"
    populations = content["populations"]
    owners = bindings.owners
    required = [id for (id,role) in owners if startswith(role,"strain")]
    _cover([p["owner"] for p in populations],required,"BINDINGS",path)
    population_values = Dict(owners[p["owner"]]=>p["value"] for p in populations)

    path = "/content/parameters"
    assignments = content["parameters"]
    declarations = bindings.declarations
    _cover([p["parameter"] for p in assignments],keys(declarations),"BINDINGS",path)
    parameter_values = map(enumerate(assignments)) do (i,assignment)
        definition = declarations[assignment["parameter"]]
        role, value = definition["role"], assignment["value"]
        _need(assignment["unit"] == definition["unit"],"BINDINGS","$path/$(i-1)/unit")
        value_path = "$path/$(i-1)/value"
        startswith(role,"K") && _need(value > 0,"SCHEMA",value_path)
        startswith(role,"n") && _need(isinteger(value) && 1 <= value <= 4,"SCHEMA",value_path)
        Dict("id"=>role,"unit"=>definition["unit"],"basis"=>definition["basis"],"value"=>value)
    end

    path = "/content/initial_counts"
    initial = content["initial_counts"]
    initial_roles = [_endpoint(bindings.addresses,i["target"],"molecular_count",path) for i in initial]
    _cover(initial_roles,keys(bindings.amounts),"BINDINGS",path)
    initial_values = Dict(role=>i["value"] for (role,i) in zip(initial_roles,initial))

    path = "/content/observables"
    observations = content["observables"]
    _unique(observations,"id",path)
    observable_values = [(o["id"],_endpoint(bindings.addresses,o["target"],"molecular_count",path)) for o in observations]
    (; population_values, parameter_values, initial_values, observable_values)
end

function _source(text,kind,expected_digest;design=nothing)
    value = _decode(text,:source)
    _need(value isa AbstractDict,"SCHEMA","")
    content = get(value,"content",nothing)
    _dispatch(content,"schema_version",VERSION_P10,"/content")
    _need(get(content,"kind",nothing) == kind,"SOURCE_KIND","/content/kind")
    template = kind == "Design" ? _template(content,"/content") : to_dict(design)["content"]["template"]
    _source_schema(value,kind,template)
    _need(_content_digest(content) == value["digest"],"SOURCE_DIGEST","/digest")
    expected_digest === nothing || _need(value["digest"] == expected_digest,"SOURCE_DIGEST","/digest")
    content
end

function _predecessor(current,previous)
    previous === nothing && return current
    _need(typeof(current) === typeof(previous),"REVISION","/content/id")
    next, old = reference(current),reference(previous)
    _need(next["id"] == old["id"],"REVISION","/content/id")
    _need(next["digest"] == old["digest"] || next["revision"] > old["revision"],"REVISION","/content/revision")
    current
end

function _experiment_source(text,design,bindings,expected_digest)
    content = _source(text,"Experiment",expected_digest;design)
    _need(_equal(content["design"],reference(design)),"DESIGN_LINK","/content/design")
    content,_experiment_bindings(content,bindings)
end

"""Parse and verify a Design, optionally against a trusted digest or predecessor."""
function from_json(::Type{Design},raw;expected_digest=nothing,previous=nothing)
    text = _text(raw)
    _design_bindings(_source(text,"Design",expected_digest))
    _predecessor(Design(_Verified(),text),previous)
end

"""Parse and verify an Experiment relative to an exact local Design."""
function from_json(::Type{Experiment},raw;design::Design,expected_digest=nothing,previous=nothing)
    text = _text(raw)
    bindings = _design_bindings(to_dict(design)["content"])
    _experiment_source(text,design,bindings,expected_digest)
    _predecessor(Experiment(_Verified(),text,design),previous)
end

function _envelope(value,metadata)
    # Preserve transport spelling for signed zero and native integer assignments.
    content = _decode(_emit(Dict("content"=>value)),:source)["content"]
    envelope = Dict{String,Any}("content"=>content,"digest"=>_content_digest(content))
    metadata === nothing || (envelope["metadata"] = metadata)
    _emit(envelope)
end

"""Commit fresh Design content, preserving a snapshot of its optional metadata."""
from_content(::Type{Design},content;metadata=nothing) = from_json(Design,_envelope(content,metadata))

"""Commit fresh Experiment content against a verified local Design."""
from_content(::Type{Experiment},content;design::Design,metadata=nothing) =
    from_json(Experiment,_envelope(content,metadata);design)
replace_content(previous::Design,content;metadata=get(to_dict(previous),"metadata",nothing)) =
    from_json(Design,_envelope(content,metadata);previous)
replace_content(previous::Experiment,content;design=previous.design,metadata=get(to_dict(previous),"metadata",nothing)) =
    from_json(Experiment,_envelope(content,metadata);design,previous)
