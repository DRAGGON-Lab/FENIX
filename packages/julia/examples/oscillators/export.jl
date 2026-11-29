using Fenix.Oscillators

# Source IDs are chosen here. FIR state IDs are assigned by the template roles.
function authored_sources(template,control)
    community = template == :three_strain
    permitted_controls = community ? ("primary","low-gain","broken-communication") : ("primary","low-gain")
    control in permitted_controls || throw(ArgumentError("control must be one of $permitted_controls"))
    low_gain = control == "low-gain"
    broken = control == "broken-communication"
    labels = Dict("schema_version"=>"0.3.0","revision"=>1)
    owners = Dict[]
    species = Dict{String,Vector{Dict}}()
    endpoints = Dict{Tuple{String,String},Dict{String,String}}()
    initial = Dict[]
    function add_owner(id,role,volume)
        species[id] = Dict[]
        push!(owners,Dict("id"=>id,"role"=>role,"volume"=>Dict("value"=>volume,"unit"=>"L"),
                          "species"=>species[id]))
    end
    function add_state(owner,role,count,kinds...)
        id = "species_$role"
        ports = Dict[]
        for (name,kind) in (("amount","molecular_count"),kinds...)
            push!(ports,Dict("id"=>name,"kind"=>kind))
            endpoints[(role,name)] = Dict("owner"=>owner,"species"=>id,"port"=>name)
        end
        push!(species[owner],Dict("id"=>id,"role"=>role,"ports"=>ports))
        push!(initial,Dict("target"=>endpoints[(role,"amount")],"value"=>count,"unit"=>"molecule"))
    end
    pop = Dict[]
    if community
        add_owner("vessel","medium",1e-12)
        for k in 1:3
            add_state("vessel","e$k",broken && k==3 ? 0.0 : 110_000.0,
                      ("out","transport_out"),("in","transport_in"))
        end
        for j in 1:3
            id = "culture$j"
            add_owner(id,"strain$j",1e-15)
            push!(pop,Dict("owner"=>id,"value"=>100))
            for k in 1:3
                count = broken && k==3 ? 0.0 : j == k ? 240.0 : 100.0
                add_state(id,"a$j$k",count,("density","density_out"),("out","transport_out"),("in","transport_in"))
            end
        end
    else
        add_owner("cell","cell",1e-15)
    end
    declarations,assignments,gates = Dict[],Dict[],Dict[]
    synthesis,losses,transport = Dict[],Dict[],Dict[]
    param(role,unit,basis,value) = begin
        id = "parameter_$role"
        push!(declarations,Dict("id"=>id,"role"=>role,"unit"=>unit,"basis"=>basis))
        push!(assignments,Dict("parameter"=>id,"value"=>value,"unit"=>unit))
        id
    end
    previous = (3,1,2)
    for i in 1:3
        id = community ? "culture$i" : "cell"
        add_state(id,"m$i",100.0)
        density = community ? () : (("density","density_out"),)
        add_state(id,"p$i",(110.0,90.0,100.0)[i],density...)
        sensor = community ? "a$i$(previous[i])" : "p$(previous[i])"
        rates = Dict("basal"=>param("b$i","molecule/s","per_representative_cell",0.01),
            "induced"=>param("h$i","molecule/s","per_representative_cell",216.0),
            "mrna_decay"=>param("gm$i","1/s","first_order",0.01),
            "translation"=>param("beta$i","1/s","protein_per_transcript",0.05),
            "protein_decay"=>param("gp$i","1/s","first_order",0.05),
            "threshold"=>param("K$i","molecule/L","density",1e17),
            "hill_n"=>param("n$i","1","dimensionless",low_gain ? 1 : 2))
        push!(gates,Dict("id"=>"gate$i","role"=>"g$i","parameters"=>rates,
              "transcript"=>endpoints[("m$i","amount")],"protein"=>endpoints[("p$i","amount")],
              "sensor"=>Dict("owner"=>id,"species"=>"species_$sensor","port"=>"density")))
    end
    if community
        for k in 1:3
            push!(synthesis,Dict("id"=>"synthesize$k","catalyst"=>endpoints[("p$k","amount")],
                                 "target"=>endpoints[("a$k$k","amount")],
                                 "rate"=>param("sigma$k","1/s","signal_per_synthase",broken && k==3 ? 0.0 : 0.154)))
            for target in ("e$k",("a$j$k" for j in 1:3)...)
                prefix = startswith(target,"e") ? "ge" : "ga"
                push!(losses,Dict("id"=>"decay_$target","target"=>endpoints[(target,"amount")],
                                  "rate"=>param(prefix*target[2:end],"1/s","first_order",0.01)))
            end
            for j in 1:3, (source,target,word) in (("a$j$k","e$k","out"),("e$k","a$j$k","in"))
                push!(transport,Dict("id"=>"exchange_$(word)$j$k","source"=>endpoints[(source,"out")],
                    "target"=>endpoints[(target,"in")],"rate"=>param("$word$j$k","1/s","first_order",0.1)))
            end
        end
    end
    design_content = merge(labels,Dict("kind"=>"Design","id"=>string(template),
        "template"=>"repressilator.$template.v1","owners"=>owners,"parameters"=>declarations,"gates"=>gates,
        "signal_synthesis"=>synthesis,"signal_losses"=>losses,"transport"=>transport))
    design = from_content(Design,design_content)
    observations = [Dict("id"=>"protein$i","target"=>endpoints[("p$i","amount")]) for i in 1:3]
    experiment_content = merge(labels,Dict("kind"=>"Experiment","id"=>replace("$template-$control","-"=>"_"),
        "design"=>reference(design),"interventions"=>[],"populations"=>pop,"parameters"=>assignments,
        "initial_counts"=>initial,"observables"=>observations))
    design,from_content(Experiment,experiment_content;design)
end

function export_case(template,output,control="primary"; budget...)
    design,experiment = authored_sources(template,control)
    method = template == :single_cell ? "Tsit5" : "Rodas5P"
    spec = SciMLExecutionSpec(time_grid=collect(0.0:5.0:80_000.0),method=method,
                            rtol=1e-8,atol=1e-9,max_step=5.0,max_nfev=2_000_000; budget...)
    run = run_experiment(experiment,spec)
    # Read back exact source documents and verify the result and manifest bytes.
    local_design = from_json(Design,to_json(design))
    local_experiment = from_json(Experiment,to_json(experiment);design=local_design)
    verified = from_json(RunRecord,result_bytes(run),manifest_bytes(run);experiment=local_experiment)
    fir = compile_experiment(local_experiment)
    result = to_dict(verified.result)
    mkdir(output)
    for (name,data) in (("design.json",to_json(local_design)),("experiment.json",to_json(local_experiment)),
                        ("fir.json",to_json(fir)),("result.json",result_bytes(verified)),
                        ("manifest.json",manifest_bytes(verified)))
        write(joinpath(output,name),data)
    end
    open(joinpath(output,"trajectory.csv"),"w") do io
        println(io,join(["time_s"; result["state_ids"]],','))
        for (time,states) in zip(result["times"],result["state_values"])
            println(io,join([time; states],','))
        end
    end
    println("Verified P10 export: ",output)
end

function export_case_cli(template,args)
    positional = copy(args)
    index = findfirst(==("--maxiters"),positional)
    if index === nothing
        budget = (;)
    else
        index < length(positional) || throw(ArgumentError("--maxiters requires an integer"))
        limit = tryparse(Int,positional[index+1])
        limit === nothing && throw(ArgumentError("--maxiters requires a positive native integer"))
        budget = (; maxiters=limit)
        deleteat!(positional,index:index+1)
    end
    1 <= length(positional) <= 2 && all(arg -> !startswith(arg,"--"),positional) ||
        throw(ArgumentError("usage: OUTPUT [CONTROL] [--maxiters INTEGER]"))
    export_case(template,positional...; budget...)
end
