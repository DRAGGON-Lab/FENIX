using Test, SHA, JSON
import Fenix
using Fenix.Oscillators

const O = Fenix.Oscillators
const SciMLBase = O.SciMLBase
const SPEC_ROOT = normpath(joinpath(@__DIR__,"..","..","..","spec","oscillators"))
const CATALOG = joinpath(SPEC_ROOT,"catalog")
const EXAMPLES = joinpath(SPEC_ROOT,"examples")

function source_pair(template)
    folder = joinpath(EXAMPLES,template)
    design = from_json(Design,read(joinpath(folder,"design.json")))
    from_json(Experiment,read(joinpath(folder,"experiment.json"));design)
end
const SINGLE_EXPERIMENT = source_pair("single-cell")
const COMMUNITY_EXPERIMENT = source_pair("three-strain")
const SINGLE_FIR = compile_experiment(SINGLE_EXPERIMENT)
const COMMUNITY_FIR = compile_experiment(COMMUNITY_EXPERIMENT)

function error_pair(call)
    try
        call()
        nothing
    catch error
        error isa ValidationError || rethrow()
        (error.category,error.path)
    end
end

function catalog_check(entry,raw)
    companions = entry["companions"]
    load(path) = read(joinpath(CATALOG,path))
    companion(key) = load(companions[key])
    design = haskey(companions,"design") ? from_json(Design,companion("design")) : nothing
    experiment(template) = if haskey(companions,"experiment")
        from_json(Experiment,companion("experiment");design)
    else
        template == "three-strain" ? COMMUNITY_EXPERIMENT : SINGLE_EXPERIMENT
    end
    kind = entry["kind"]
    id = entry["id"]
    if kind == "bioir"
        if id == "source-rename-experiment" || haskey(companions,"experiment") &&
            !endswith(entry["input"],"/design.json")
            previous = haskey(companions,"predecessor") ? SINGLE_EXPERIMENT : nothing
            return from_json(Experiment,raw;design,previous)
        end
        previous = haskey(companions,"predecessor") ? from_json(Design,companion("predecessor")) : nothing
        return from_json(Design,raw;previous)
    elseif kind == "fir"
        expected = haskey(companions,"experiment") ? experiment("") : nothing
        return from_json(FIR,raw;experiment=expected)
    elseif kind == "ode-result"
        fir = haskey(companions,"fir") ? from_json(FIR,companion("fir")) : COMMUNITY_FIR
        return from_json(ODEResult,raw;fir)
    elseif kind == "run-manifest"
        template = startswith(id,"three-strain") ? "three-strain" : "single-cell"
        result = haskey(companions,"result") ? companion("result") : read(joinpath(EXAMPLES,template,"zero-grid.result.json"))
        return from_json(RunRecord,result,raw;experiment=experiment(template))
    end
    error("Unexpected catalog kind $kind")
end

@testset "Literal native wire and exact identity" begin
    entries = JSON.parsefile(joinpath(CATALOG,"catalog.json"))["cases"]
    supported = filter(entry -> !(entry["expected"]["stage"] in ("study","installed_legacy","independent_reference")),entries)
    @test length(supported) == 68
    for entry in supported
        @testset "$(entry["id"])" begin
            raw = read(joinpath(CATALOG,entry["input"]))
            @test bytes2hex(sha256(raw)) == entry["sha256"]
            expected = entry["expected"]
            if expected["outcome"] == "reject"
                @test error_pair(() -> catalog_check(entry,raw)) == (expected["category"],expected["pointer"])
            else
                value = catalog_check(entry,raw)
                if value isa RunRecord
                    @test manifest_bytes(value) == raw
                else
                    @test codeunits(to_json(value)) == raw
                end
                if haskey(entry,"identity")
                    fixture = entry["identity"]
                    @test model_bytes(value) == read(joinpath(CATALOG,fixture["model"]))
                    @test identity_bytes(value) == read(joinpath(CATALOG,fixture["identity"]))
                    @test digest(value) == fixture["digest"]
                end
            end
        end
    end
end

@testset "Immutable sources, complete producer maps and standalone FIR" begin
    for model in (SINGLE_FIR,COMMUNITY_FIR)
        data = to_dict(model)
        model_digest = digest(model)
        @test normalized_model(model) == O._normalize(normalized_model(model))
        data["model"]["states"][1]["initial"] = 99.0
        @test digest(model) == model_digest
    end
    for (experiment,template,dimensions) in ((SINGLE_EXPERIMENT,"single-cell",(6,21,15)),
                                                (COMMUNITY_EXPERIMENT,"three-strain",(18,54,48)))
        content = to_dict(experiment.design)["content"]
        author = from_content(Design,content;metadata=Dict("description"=>"A prototype Ω"))
        @test digest(author) == digest(experiment.design)
        @test to_dict(author)["metadata"]["description"] == "A prototype Ω"
        content["owners"][1]["volume"]["value"] *= 2
        content["revision"] += 1
        replacement = replace_content(author,content)
        @test digest(author) != digest(replacement)
        exp_content = to_dict(experiment)["content"]
        @test error_pair(() -> from_content(Experiment,exp_content;design=replacement)) == ("DESIGN_LINK","/content/design")
        exp_content["design"] = reference(replacement)
        exp_content["revision"] += 1
        replaced = replace_content(experiment,exp_content;design=replacement)
        compiled = compile_experiment(experiment)
        @test digest(compiled) != digest(compile_experiment(replaced))
        data = to_dict(compiled)
        @test Tuple(length(data["model"][key]) for key in ("states","parameters","reactions")) == dimensions
        literal = from_json(FIR,read(joinpath(EXAMPLES,template,"fir.json"));experiment)
        @test model_bytes(literal) == model_bytes(compiled)
        @test identity_bytes(literal) == identity_bytes(compiled)
        mutated = deepcopy(data)
        mutated["provenance"]["symbol_map"]["reactions"][1]["source_function"] = "different"
        text = O._emit(mutated)
        @test digest(from_json(FIR,text)) == digest(compiled)
        @test error_pair(() -> from_json(FIR,text;experiment)) ==
              ("SOURCE_CORRESPONDENCE","/provenance/symbol_map/reactions")
        data["provenance"] = nothing
        @test digest(from_json(FIR,O._emit(data))) == digest(compiled)
        @test error_pair(() -> from_json(FIR,O._emit(data);experiment)) == ("SOURCE_CORRESPONDENCE","/provenance")
    end
    source = to_dict(COMMUNITY_EXPERIMENT)["content"]
    source["populations"][1]["value"] = 100.0
    @test error_pair(() -> from_content(Experiment,source;design=COMMUNITY_EXPERIMENT.design)) ==
          ("INTEGER_TOKEN","/content/populations/0/value")
end

settings(grid,method="Tsit5";budget=50_000,profile="ode") =
    ODEExecutionSpec(time_grid=grid,method=method,rtol=1e-8,atol=1e-8,max_step=5.0,max_nfev=budget;profile)

@testset "SciML methods, requested grids and verified record capture" begin
    for (experiment,fir) in ((SINGLE_EXPERIMENT,SINGLE_FIR),(COMMUNITY_EXPERIMENT,COMMUNITY_FIR))
        for method in ("Tsit5","Rodas5P"), grid in ([-0.0,5.0],[5.0,10.0],[-0.0])
            spec = settings(grid,method)
            record = run_experiment(experiment,spec)
            result,manifest = to_dict(record.result),to_dict(record.manifest)
            @test isequal(result["times"],grid)
            @test isequal(manifest["execution"]["time_grid"],grid)
            @test result["fir_digest"] == digest(fir)
            @test (manifest["evaluations"]["nfev"] == 0) == (length(grid) == 1)
            @test manifest["backend"]["solver"]["options"]["maxiters"] == 1_000_000
            @test manifest["backend"]["solver"]["options"]["save_start"] == iszero(first(grid))
            @test manifest["backend"]["solver"]["options"]["jacobian"] == "state_dependent_exact_inplace"
            @test manifest["backend"]["solver"]["options"]["time_derivative"] == "autonomous_zero_inplace"
            rb,mb = result_bytes(record),manifest_bytes(record)
            verified = from_json(RunRecord,rb,mb;experiment,expected_manifest_sha256=bytes2hex(sha256(mb)))
            @test result_bytes(verified) == rb
            @test manifest_bytes(verified) == mb
            fill!(rb,0x20)
            fill!(mb,0x20)
            @test result_bytes(verified) == result_bytes(record)
            @test manifest_bytes(verified) == manifest_bytes(record)
        end
    end
    source = to_dict(SINGLE_EXPERIMENT)["content"]
    source["observables"] = []
    empty = from_content(Experiment,source;design=SINGLE_EXPERIMENT.design)
    @test to_dict(run_experiment(empty,settings([0.0,1.0])).result)["observable_values"] == [[],[]]
    compiles,solves = Ref(0),Ref(0)
    compile(experiment) = (compiles[] += 1; compile_experiment(experiment))
    solve(fir,spec) = (solves[] += 1; solve_ode(fir,spec))
    spec = settings([-0.0,5.0],"Rodas5P")
    captured = O._capture(SINGLE_EXPERIMENT,spec;compile,solve)
    @test (compiles[],solves[]) == (1,1)
    verified = O._read_record(result_bytes(captured),manifest_bytes(captured);experiment=SINGLE_EXPERIMENT,compile)
    @test (compiles[],solves[]) == (2,1)
    @test result_bytes(verified) == result_bytes(captured)
    @test manifest_bytes(verified) == manifest_bytes(captured)
    zero_backend(problem,spec) = error("zero grid must bypass backend")
    @test O._solve_ode(SINGLE_FIR,settings([-0.0]),zero_backend).nfev == 0
end

@testset "Portable exact integers and signed zero transport" begin
    utf8 = repeat("Ω🔬-0.0\r\n",1024)
    @test O._sha(utf8) == bytes2hex(sha256(Vector{UInt8}(codeunits(utf8))))
    experiment = SINGLE_EXPERIMENT
    record = run_experiment(experiment,settings([-0.0]))
    result,manifest = to_dict(record.result),to_dict(record.manifest)
    huge = big(10)^99 + 1
    manifest["execution"]["max_nfev"] = huge
    manifest["backend"]["solver"]["options"]["maxiters"] = huge
    result_raw = replace(to_json(record.result),"\"times\":[-0.0]"=>"\"times\":[-0]")
    manifest["output"]["sha256"] = bytes2hex(sha256(result_raw))
    verified = from_json(RunRecord,result_raw,O._emit(manifest);experiment)
    @test signbit(only(to_dict(verified.result)["times"]))
    @test to_dict(verified.manifest)["execution"]["max_nfev"] == huge
    @test to_dict(verified.manifest)["backend"]["solver"]["options"]["maxiters"] == huge
    bad_manifest = deepcopy(manifest)
    bad_manifest["execution"]["time_grid"][1] = 0.0
    @test error_pair(() -> from_json(RunRecord,result_raw,O._emit(bad_manifest);experiment)) ==
          ("GRID","/execution/time_grid")
    bad_manifest = deepcopy(manifest)
    bad_manifest["timing"]["finished_at_utc"] = "2026-02-30T00:00:00.000000Z"
    @test error_pair(() -> from_json(RunRecord,result_raw,O._emit(bad_manifest);experiment)) ==
          ("TIMESTAMP","/timing/finished_at_utc")
    observable = first(result["observable_state_ids"])
    state = findfirst(==(observable),result["state_ids"])
    result["state_values"][1][state] = -0.0
    result["observable_values"][1][1] = 0.0
    @test error_pair(() -> from_json(ODEResult,O._emit(result);fir=SINGLE_FIR)) ==
          ("OBSERVABLE_COPY","/observable_values/0/0")
    @test error_pair(() -> from_json(RunRecord,result_bytes(record),manifest_bytes(record);experiment,
         expected_manifest_sha256=repeat("0",64))) == ("MANIFEST_CHECKSUM","")
end

function execution_category(call)
    try
        call()
        nothing
    catch error
        error isa Fenix.Execution.ODEExecutionError || rethrow()
        error.category
    end
end

@testset "Backend-specific relative tolerance floor" begin
    floor = 100 * eps(Float64)
    result = read(joinpath(EXAMPLES,"single-cell","zero-grid.result.json"))
    for language in ("python","julia"), rtol in (floor,prevfloat(floor))
        manifest = O._decode(read(joinpath(EXAMPLES,"single-cell",
            "zero-grid.$language.manifest.json")),:manifest)
        manifest["execution"]["rtol"] = rtol
        encoded = O._emit(manifest)
        readback() = from_json(RunRecord,result,encoded;experiment=SINGLE_EXPERIMENT)
        if language == "python" && rtol < floor
            @test error_pair(readback) == ("SCHEMA","/execution/rtol")
        else
            @test manifest_bytes(readback()) == codeunits(encoded)
        end
    end
end

@testset "P10 SciML iteration budgets" begin
    maxiters(record) = to_dict(record.manifest)["backend"]["solver"]["options"]["maxiters"]
    grid = [0.0,5.0,10.0]
    default = SciMLExecutionSpec(time_grid=grid,method="Tsit5",rtol=1e-8,atol=1e-8,
                                 max_step=5.0,max_nfev=50_000)
    @test default.maxiters === 1_000_000
    for invalid in (0,-1,1.5,1.0,true,big(typemax(Int))+1)
        error = try
            SciMLExecutionSpec(default.ode;maxiters=invalid)
        catch failure
            failure
        end
        @test error isa Fenix.Execution.ExecutionValidationError
        @test error.path == "/maxiters"
    end
    for method in ("Tsit5","Rodas5P")
        ode = settings(grid,method)
        baseline = run_experiment(SINGLE_EXPERIMENT,ode)
        @test maxiters(baseline) == 1_000_000
        low = SciMLExecutionSpec(ode;maxiters=1)
        attempts = Ref(0)
        short_solve(fir,spec) = (attempts[] += 1; solve_ode(fir,spec))
        failure = try
            O._capture(SINGLE_EXPERIMENT,low;solve=short_solve)
        catch error
            error
        end
        @test failure isa Fenix.Execution.ODEExecutionError
        @test failure.category == "INTEGRATION_FAILURE"
        @test occursin("MaxIters",failure.message)
        @test attempts[] == 1
        @test_throws Fenix.Execution.ODEExecutionError run_experiment(SINGLE_EXPERIMENT,low)

        cap = UInt32(137)
        spec = SciMLExecutionSpec(ode;maxiters=cap)
        seen = Ref(0)
        function forward(problem,algorithm;maxiters,kwargs...)
            @test maxiters === cap
            @test nameof(typeof(algorithm)) == Symbol(method)
            seen[] += 1
            SciMLBase.solve(problem,algorithm;maxiters,kwargs...)
        end
        probe(problem,spec) = O._sciml_solve(problem,spec,forward)
        @test O._solve_ode(SINGLE_FIR,spec,probe).spec === spec
        @test seen[] == 1
        record = run_experiment(SINGLE_EXPERIMENT,spec)
        @test maxiters(record) == cap
        @test to_dict(record.manifest)["execution"]["max_nfev"] == ode.max_nfev
        @test to_dict(record.result) == to_dict(baseline.result)
        @test to_dict(record.result)["fir_digest"] == digest(SINGLE_FIR)
        verified = from_json(RunRecord,result_bytes(record),manifest_bytes(record);experiment=SINGLE_EXPERIMENT)
        @test manifest_bytes(verified) == manifest_bytes(record)
        @test maxiters(verified) == cap
        @test execution_category(() -> run_experiment(SINGLE_EXPERIMENT,
            SciMLExecutionSpec(settings(grid,method;budget=1);maxiters=cap))) == "WORK_LIMIT"

        large = big(2)^53+1
        if large <= typemax(Int)
            record = run_experiment(SINGLE_EXPERIMENT,SciMLExecutionSpec(ode;maxiters=large))
            @test maxiters(record) == large
            verified = from_json(RunRecord,result_bytes(record),manifest_bytes(record);experiment=SINGLE_EXPERIMENT)
            @test manifest_bytes(verified) == manifest_bytes(record)
            @test maxiters(verified) == large
        end
    end
end

@testset "Native callbacks, stage domain and failure before receipt" begin
    for (fir,dimension,sensing) in ((SINGLE_FIR,6,"p3"),(COMMUNITY_FIR,18,"a13"))
        spec = settings([0.0,5.0],"Rodas5P")
        function probe(problem,spec)
            u = copy(problem.u0)
            kernel = problem.f
            matrix = fill(NaN,dimension,dimension)
            kernel.jac(matrix,u,nothing,0.0)
            @test all(isfinite,matrix)
            gradient = fill(NaN,dimension)
            kernel.tgrad(gradient,u,nothing,0.0)
            @test all(iszero,gradient)
            ids = [state["id"] for state in normalized_model(fir)["states"]]
            u[findfirst(==(sensing),ids)] = -1.0
            @test execution_category(() -> kernel(zeros(dimension),u,nothing,0.0)) == "STAGE_DOMAIN"
            @test execution_category(() -> kernel.jac(matrix,u,nothing,0.0)) == "STAGE_DOMAIN"
            u .= problem.u0
            u[findfirst(==("m1"),ids)] = -1.0
            kernel(zeros(dimension),u,nothing,0.0) # linear finite signed stage
            u[1] = Inf
            @test execution_category(() -> kernel(zeros(dimension),u,nothing,0.0)) == "NONFINITE"
            O._sciml_solve(problem,spec)
        end
        @test O._solve_ode(fir,spec,probe).nfev > 0
    end
    @test execution_category(() -> run_experiment(SINGLE_EXPERIMENT,settings([0.0,1.0];budget=1))) == "WORK_LIMIT"
    @test execution_category(() -> run_experiment(SINGLE_EXPERIMENT,settings([0.0];profile="ssa"))) == "UNSUPPORTED_PROFILE"
    # Scaled exact derivative and import coefficients survive intermediate ratios
    # outside binary64 range when the final entry is representable.
    gate = O._Gate(1,2,3,1e100,1e-310,1,0.0,1.0,0.0,0.0,0.0)
    @test isapprox(O._transcription_slope(0.0,0.0,gate),-1e210;rtol=1e-14)
    @test O._scaled_product((0.0,1e250),(1e-200,)) == 0.0
    @test isapprox(O._scaled_product((1e-200,1e250),(1e-200,)),1e250;rtol=1e-14)
    spec = settings([0.0,1.0])
    for (times,counts,status,expected) in (([0.0],0.0, SciMLBase.ReturnCode.Success,"INCOMPLETE_OUTPUT"),
                                          ([0.0,0.5],0.0,SciMLBase.ReturnCode.Success,"INCOMPLETE_OUTPUT"),
                                          ([0.0,1.0],-1.0,SciMLBase.ReturnCode.Success,"NEGATIVE_OUTPUT"),
                                          ([0.0,1.0],Inf,SciMLBase.ReturnCode.Success,"NONFINITE"),
                                          ([0.0,1.0],0.0,SciMLBase.ReturnCode.MaxIters,"INTEGRATION_FAILURE"))
        backend(problem,spec) = (retcode=status,t=times,u=[fill(counts,6) for _ in times],stats=(njacs=0,nw=0))
        solve(fir,spec) = O._solve_ode(fir,spec,backend)
        @test execution_category(() -> O._capture(SINGLE_EXPERIMENT,spec;solve)) == expected
    end
end
