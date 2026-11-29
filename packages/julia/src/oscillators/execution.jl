const DEFAULT_MAXITERS = 1_000_000

"""P10 SciML settings with independent RHS and backend iteration budgets."""
struct SciMLExecutionSpec{I<:Integer}
    ode::ODEExecutionSpec
    maxiters::I

    function SciMLExecutionSpec(ode::ODEExecutionSpec; maxiters=DEFAULT_MAXITERS)
        maxiters isa Integer && !(maxiters isa Bool) && 1 <= maxiters <= typemax(Int) ||
            throw(Execution.ExecutionValidationError("EXECUTION_SPEC","/maxiters",
                "require an exact integer in 1:typemax(Int)"))
        new{typeof(maxiters)}(ode,maxiters)
    end
end

SciMLExecutionSpec(; maxiters=DEFAULT_MAXITERS, kwargs...) =
    SciMLExecutionSpec(ODEExecutionSpec(; kwargs...); maxiters)

const _ExecutionSpec = Union{ODEExecutionSpec,SciMLExecutionSpec}
_ode_spec(spec::ODEExecutionSpec) = spec
_ode_spec(spec::SciMLExecutionSpec) = spec.ode
_iteration_budget(::ODEExecutionSpec) = DEFAULT_MAXITERS
_iteration_budget(spec::SciMLExecutionSpec) = spec.maxiters

struct _Gate
    transcript::Int
    protein::Int
    sensor::Int
    volume::Float64
    threshold::Float64
    exponent::Int
    basal::Float64
    induced::Float64
    transcript_loss::Float64
    translate::Float64
    protein_loss::Float64
end

struct _Transfer
    inner::Int
    volume::Float64
    population::Float64
    synthesis::Float64
    loss::Float64
    influx::Float64
    efflux::Float64
end

struct _Channel
    medium::Int
    synthesizer::Int
    medium_volume::Float64
    medium_loss::Float64
    transfers::NTuple{3,_Transfer}
end

function _gates(model,indices,volumes,rates)
    ntuple(3) do i
        prev = PREVIOUS_GATE[i]
        single = model["template"] == SINGLE
        owner = single ? "cell" : "strain$i"
        _Gate(indices["m$i"],indices["p$i"],indices[single ? "p$prev" : "a$i$prev"],volumes[owner],
              rates["K$i"],Int(rates["n$i"]),rates["b$i"],rates["h$i"],
              rates["gm$i"],rates["beta$i"],rates["gp$i"])
    end
end

function _channels(model,indices,volumes,rates)
    model["template"] == SINGLE && return ()
    ntuple(3) do k
        transfers = ntuple(3) do j
            owner = "strain$j"
            _Transfer(indices["a$j$k"],volumes[owner],model["populations"][owner],
                      j==k ? rates["sigma$k"] : 0.0,rates["ga$j$k"],rates["in$j$k"],rates["out$j$k"])
        end
        _Channel(indices["e$k"],indices["p$k"],volumes["medium"],rates["ge$k"],transfers)
    end
end

function _hill(density,threshold,exponent)
    if density <= threshold
        ratio = density/threshold
        return inv(1 + ratio^exponent)
    end
    power = (threshold/density)^exponent
    power/(1+power)
end

# Accumulate powers of two separately so a representable derivative cannot
# overflow (or vanish) solely due to a denominator or ratio intermediate.
function _scaled_product(numerators,denominators)
    mantissa,exponent = 1.0,0
    for value in numerators
        iszero(value) && return 0.0
        fraction,power = frexp(value)
        mantissa *= fraction
        exponent += power
    end
    for value in denominators
        fraction,power = frexp(value)
        mantissa /= fraction
        exponent -= power
    end
    ldexp(mantissa,exponent)
end

function _transcription_slope(count,density,gate)
    n, threshold, volume = gate.exponent, gate.threshold, gate.volume
    iszero(gate.induced) && return -0.0
    if density <= threshold
        ratio = density/threshold
        prefactor = Float64(n)/(1 + ratio^n)^2
        magnitude = _scaled_product((gate.induced,prefactor,ntuple(_ -> count,n-1)...),
                                    ntuple(i -> isodd(i) ? volume : threshold,2*n))
        return -magnitude
    end
    power = (threshold/density)^n
    prefactor = Float64(n)/(1+power)^2
    -_scaled_product((gate.induced,prefactor,ntuple(i -> isodd(i) ? volume : threshold,2*n)...),
                     ntuple(_ -> count,n+1))
end

function _signal_rhs!(du,u,channel,fail)
    medium, transfers = channel.medium, channel.transfers
    density = u[medium]/channel.medium_volume
    isfinite(density) || fail("NONFINITE","nonfinite medium density")
    exports = ntuple(i -> transfers[i].efflux*u[transfers[i].inner],3)
    imports = ntuple(i -> transfers[i].influx*(transfers[i].volume*density),3)
    for (i,transfer) in enumerate(transfers)
        du[transfer.inner] = transfer.synthesis*u[channel.synthesizer] + imports[i] -
                             (exports[i] + transfer.loss*u[transfer.inner])
    end
    out1,out2,out3 = ntuple(i -> transfers[i].population*exports[i],3)
    in1,in2,in3 = ntuple(i -> transfers[i].population*imports[i],3)
    du[medium] = ((out1+out2)+out3) - (((in1+in2)+in3) + channel.medium_loss*u[medium])
    nothing
end

function _signal_jacobian!(jac,channel)
    medium = channel.medium
    jac[medium,medium] = -channel.medium_loss
    for transfer in channel.transfers
        inner = transfer.inner
        inward = _scaled_product((transfer.influx,transfer.volume),(channel.medium_volume,))
        jac[inner,medium] = inward
        jac[inner,inner] = -transfer.loss-transfer.efflux
        jac[inner,channel.synthesizer] = transfer.synthesis
        jac[medium,inner] = transfer.population*transfer.efflux
        jac[medium,medium] -= transfer.population*inward
    end
    nothing
end

function _kernel(model,spec)
    ids = Tuple(state["id"] for state in model["states"])
    indices = Dict(id=>i for (i,id) in enumerate(ids))
    volumes = Dict(id=>Float64(item["value"]) for (id,item) in model["geometry"])
    rates = Dict(p["id"]=>Float64(p["value"]) for p in model["parameters"])
    gates = _gates(model,indices,volumes,rates)
    channels = _channels(model,indices,volumes,rates)
    calls = Ref(0)
    fail(category,message;cause=nothing) =
        throw(Execution.ODEExecutionError(category,spec,calls[],message,cause))
    function domain(u,t)
        isfinite(t) && all(isfinite,u) || fail("NONFINITE","nonfinite internal stage")
        for gate in gates
            u[gate.sensor] >= 0 || fail("STAGE_DOMAIN","negative sensing stage for $(ids[gate.sensor]) at $t")
        end
        nothing
    end
    function density(u,gate)
        value = u[gate.sensor]/gate.volume
        isfinite(value) || fail("NONFINITE","nonfinite sensing density")
        value
    end
    function rhs!(du,u,_,t)
        calls[] < spec.max_nfev || fail("WORK_LIMIT","RHS evaluation budget exhausted")
        calls[] += 1
        domain(u,t)
        for gate in gates
            m,p = gate.transcript,gate.protein
            h = _hill(density(u,gate),gate.threshold,gate.exponent)
            du[m] = (gate.basal + gate.induced*h) - gate.transcript_loss*u[m]
            du[p] = gate.translate*u[m] - gate.protein_loss*u[p]
        end
        for channel in channels
            _signal_rhs!(du,u,channel,fail)
        end
        all(isfinite,du) || fail("NONFINITE","nonfinite RHS arithmetic")
        nothing
    end
    function jac!(matrix,u,_,t)
        domain(u,t)
        fill!(matrix,0.0)
        for gate in gates
            m,p,sensor = gate.transcript,gate.protein,gate.sensor
            matrix[m,m] = -gate.transcript_loss
            matrix[p,m] = gate.translate
            matrix[p,p] = -gate.protein_loss
            matrix[m,sensor] = _transcription_slope(u[sensor],density(u,gate),gate)
        end
        for channel in channels
            _signal_jacobian!(matrix,channel)
        end
        all(isfinite,matrix) || fail("NONFINITE","nonfinite Jacobian arithmetic")
        nothing
    end
    function tgrad!(gradient,u,_,t)
        domain(u,t)
        fill!(gradient,0.0)
        nothing
    end
    (;rhs!,jac!,tgrad!,calls,fail)
end

function _sciml_solve(problem,settings,solve=SciMLBase.solve)
    spec = _ode_spec(settings)
    algorithm = spec.method == "Tsit5" ? OrdinaryDiffEqTsit5.Tsit5() : OrdinaryDiffEqRosenbrock.Rodas5P()
    solve(problem,algorithm; reltol=spec.rtol,abstol=spec.atol,dtmax=spec.max_step,
        saveat=collect(spec.time_grid),save_start=first(spec.time_grid)==0.0,
        save_end=true,save_everystep=false,dense=false,adaptive=true,dt=nothing,force_dtmin=false,
        maxiters=_iteration_budget(settings),callback=nothing)
end

"""Solve the validated FIR on the requested grid using Tsit5 or Rodas5P."""
solve_ode(fir::FIR,spec::_ExecutionSpec) = _solve_ode(fir,spec,_sciml_solve)

function _samples(result,grid,dimension,fail)
    SciMLBase.successful_retcode(result.retcode) || fail("INTEGRATION_FAILURE","backend returned $(result.retcode)")
    length(result.t) == length(grid) == length(result.u) ||
        fail("INCOMPLETE_OUTPUT","backend returned an incomplete grid")
    # SciML may normalize a zero start time. Keep the requested sign on transport.
    all(t isa Float64 && t == requested for (t,requested) in zip(result.t,grid)) ||
        fail("INCOMPLETE_OUTPUT","backend returned misaligned times")
    for row in result.u
        length(row) == dimension && all(x -> x isa Float64,row) ||
            fail("INCOMPLETE_OUTPUT","backend returned invalid state columns")
        all(isfinite,row) || fail("NONFINITE","nonfinite returned counts")
        all(>=(0),row) || fail("NEGATIVE_OUTPUT","negative returned counts")
    end
    Tuple(Tuple(row) for row in result.u)
end

function _solve_ode(fir::FIR,settings::_ExecutionSpec,backend)
    spec = _ode_spec(settings)
    model = normalized_model(fir)
    kernel = _kernel(model,spec)
    spec.profile == "ode" || kernel.fail("UNSUPPORTED_PROFILE","P10 supports deterministic ode only")
    declarations = model["states"]
    initial = Float64[s["initial"] for s in declarations]
    njev,nw = 0,0
    if last(spec.time_grid) == 0
        states = (Tuple(initial),)
    else
        f = SciMLBase.ODEFunction{true}(kernel.rhs!;jac=kernel.jac!,tgrad=kernel.tgrad!)
        problem = SciMLBase.ODEProblem(f,initial,(0.0,last(spec.time_grid)))
        solution = try
            backend(problem,settings)
        catch error
            if error isa SingularException || error isa OverflowError
                kernel.fail("INTEGRATION_FAILURE",sprint(showerror,error);cause=error)
            end
            rethrow()
        end
        states = _samples(solution,spec.time_grid,length(initial),kernel.fail)
        njev,nw = solution.stats.njacs,solution.stats.nw
    end
    observations = model["observables"]
    columns = _observable_columns(model)
    observed = Tuple(Tuple(row[i] for i in columns) for row in states)
    (; times=spec.time_grid,state_ids=Tuple(s["id"] for s in declarations),state_values=states,
       observable_ids=Tuple(o["id"] for o in observations),observable_values=observed,
       fir_digest=digest(fir),spec=settings,nfev=kernel.calls[],njev,nw)
end

function _observable_columns(model)
    indices = Dict(state["id"]=>i for (i,state) in enumerate(model["states"]))
    [indices[o["state"]] for o in model["observables"]]
end
