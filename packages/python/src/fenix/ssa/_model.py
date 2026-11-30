"""P05 sources, exact projection, and FIR identity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Self

from fenix.bioir._json import canonical_bytes

from ._wire import (
    MAX_COUNT,
    VERSION,
    array,
    digest,
    emit,
    equal,
    fail,
    identifier,
    index,
    integer,
    number,
    obj,
    parse,
    sha,
)


def _header(value: dict[str, Any]) -> None:
    equal(value["schema_version"], VERSION, "capability")
    identifier(value["id"])
    value["revision"] = integer(value["revision"], 1)


def _reference(value: Any) -> dict[str, Any]:
    checked = obj(value, "schema_version id revision digest")
    _header(checked)
    digest(checked["digest"])
    return checked


def _compartment(value: Any) -> None:
    value = obj(value, "volume unit")
    equal(value["unit"], "L")
    if type(value["volume"]) is dict:
        fail("compartment volume must be a fixed scalar", "capability")
    value["volume"] = number(value["volume"], positive=True)


def _capabilities(value: Any) -> bool:
    value = obj(value, "ode ssa")
    equal(value["ssa"], True, "capability")
    if type(value["ode"]) is not bool:
        fail("ode capability must be boolean")
    return value["ode"]


def _states(value: Any, *, fir: bool) -> dict[str, Any]:
    rows = []
    for row in array(value):
        row = obj(row, "id unit initial_count" if fir else "id unit")
        identifier(row["id"])
        equal(row["unit"], "molecule")
        if fir:
            row["initial_count"] = integer(row["initial_count"])
        rows.append(row)
    return index(rows, "id", nonempty=True)


def _parameters(value: Any, *, declarations: bool, assignments: bool) -> dict[str, Any]:
    rows = []
    fields = (
        "id" + (" unit" if declarations else "") + (" value" if assignments else "")
    )
    for row in array(value):
        row = obj(row, fields)
        identifier(row["id"])
        if declarations and row["unit"] not in ("events/s", "1/s"):
            fail("invalid microscopic rate unit")
        if assignments:
            row["value"] = number(row["value"])
        rows.append(row)
    return index(rows, "id", nonempty=True)


def _count_vector(
    value: Any,
    minimum: int,
    maximum: int,
    *,
    nonempty: bool = False,
    addition: bool = False,
) -> dict[str, Any]:
    rows = []
    for row in array(value):
        row = obj(row, "state count")
        identifier(row["state"])
        row["count"] = integer(
            row["count"], -MAX_COUNT if addition else minimum, MAX_COUNT
        )
        if addition and row["count"] < 0:
            fail("scheduled removals are ineligible", "capability")
        if row["count"] < minimum:
            fail("expected a positive count addition")
        if row["count"] > maximum:
            fail("only unit reaction multiplicity is eligible", "capability")
        rows.append(row)
    return index(rows, "state", nonempty=nonempty)


def _deltas(value: Any, id_key: str, weight_key: str) -> dict[str, Any]:
    rows = []
    for row in array(value):
        row = obj(row, f"{id_key} {weight_key}")
        identifier(row[id_key])
        row[weight_key] = integer(row[weight_key], -1, 1)
        if row[weight_key] == 0:
            fail("zero stoichiometric term", "source-identity")
        rows.append(row)
    return index(rows, id_key)


def _reactions(
    value: Any, states: dict[str, Any], params: dict[str, Any], *, fir: bool, dual: bool
) -> dict[str, Any]:
    rows = []
    used = set()
    for row in array(value):
        row = obj(
            row,
            "id reactants products microscopic_rate"
            + (" updates deterministic_flux" if fir else ""),
        )
        identifier(row["id"])
        reactants = _count_vector(row["reactants"], 1, 1)
        products = _count_vector(row["products"], 1, 1)
        if (
            max(len(reactants), len(products)) != 1
            or reactants.keys() & products.keys()
        ):
            fail(
                "only source, sink and distinct-state conversion channels are eligible",
                "capability",
            )
        if (reactants.keys() | products.keys()) - states.keys():
            fail("reaction refers to undeclared state", "source-identity")
        if type(row["microscopic_rate"]) is dict:
            fail("hazards require a microscopic parameter ID", "capability")
        rate = identifier(row["microscopic_rate"])
        if rate not in params:
            fail("reaction refers to undeclared microscopic rate", "source-identity")
        equal(
            params[rate]["unit"], "1/s" if reactants else "events/s", "source-identity"
        )
        used.add(rate)
        if fir:
            updates, flux = _derived_reaction(row, dual)
            actual = _deltas(row["updates"], "state", "delta")
            if sorted(actual.values(), key=lambda item: item["state"]) != updates:
                fail("stoichiometric updates disagree with channel", "source-identity")
            equal(row["deterministic_flux"], flux, "source-identity")
            row["updates"] = updates
        rows.append(row)
    if used != params.keys():
        fail(
            "microscopic parameter declarations lack exact role coverage",
            "source-identity",
        )
    return index(rows, "id", nonempty=True)


def _derived_reaction(
    row: dict[str, Any], dual: bool
) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    updates = [
        {"state": term["state"], "delta": delta}
        for field, delta in (("reactants", -1), ("products", 1))
        for term in row[field]
    ]
    flux = None
    if dual:
        flux = {"parameter": row["microscopic_rate"]}
        if row["reactants"]:
            flux["state"] = row["reactants"][0]["state"]
    return sorted(updates, key=lambda term: term["state"]), flux


def _observables(value: Any) -> dict[str, Any]:
    rows = []
    for row in array(value):
        row = obj(row, "id state")
        identifier(row["id"])
        identifier(row["state"])
        rows.append(row)
    return index(rows, "id")


def _schedule(value: Any) -> dict[float, Any]:
    rows = []
    for row in array(value):
        if (
            type(row) is dict
            and "time" in row
            and ("set_counts" in row or "removals" in row)
        ):
            fail("only scheduled count additions are eligible", "capability")
        row = obj(row, "time additions")
        row["time"] = number(row["time"], positive=True)
        _count_vector(row["additions"], 1, MAX_COUNT, nonempty=True, addition=True)
        rows.append(row)
    return index(rows, "time")


def _coverage(
    states: dict[str, Any],
    observables: dict[str, Any],
    schedule: dict[float, Any],
    dual: bool,
) -> None:
    observed = {row["state"] for row in observables.values()}
    added = {term["state"] for row in schedule.values() for term in row["additions"]}
    if (observed | added) - states.keys():
        fail("observation or addition refers to undeclared state", "source-identity")
    if dual and schedule:
        fail("dual-capability FIR cannot carry interventions", "capability")


def _design(value: Any) -> dict[str, Any]:
    value = obj(
        value,
        "kind schema_version id revision compartment states parameters reactions capabilities",
    )
    _header(value)
    equal(value["kind"], "Design")
    _compartment(value["compartment"])
    dual = _capabilities(value["capabilities"])
    states = _states(value["states"], fir=False)
    params = _parameters(value["parameters"], declarations=True, assignments=False)
    _reactions(value["reactions"], states, params, fir=False, dual=dual)
    return dict(value)


def _experiment(value: Any) -> dict[str, Any]:
    value = obj(
        value,
        "kind schema_version id revision design parameters initial_counts observables interventions",
    )
    _header(value)
    equal(value["kind"], "Experiment")
    _reference(value["design"])
    _parameters(value["parameters"], declarations=False, assignments=True)
    _count_vector(value["initial_counts"], 0, MAX_COUNT, nonempty=True)
    _observables(value["observables"])
    _schedule(value["interventions"])
    return dict(value)


@dataclass(frozen=True, slots=True, init=False)
class _Source:
    _content: bytes
    digest: str

    @classmethod
    def _checked(cls, content: dict[str, Any]) -> Self:
        data = canonical_bytes(content)
        value = object.__new__(cls)
        object.__setattr__(value, "_content", data)
        object.__setattr__(value, "digest", sha(data))
        return value

    @property
    def content(self) -> dict[str, Any]:
        # A fresh decoded snapshot keeps all stored state immutable.
        return obj_snapshot(self._content)

    @property
    def reference(self) -> dict[str, Any]:
        content = self.content
        return {key: content[key] for key in ("schema_version", "id", "revision")} | {
            "digest": self.digest
        }

    def to_json(self) -> bytes:
        return (
            b'{"content":'
            + self._content
            + b',"digest":"'
            + self.digest.encode()
            + b'"}'
        )


def obj_snapshot(raw: bytes) -> dict[str, Any]:
    import json

    return dict(json.loads(raw))


class Design(_Source):
    __slots__ = ()

    def __init__(self, content: dict[str, Any]) -> None:
        checked = self._checked(_design(parse(emit(content))))
        object.__setattr__(self, "_content", checked._content)
        object.__setattr__(self, "digest", checked.digest)


class Experiment(_Source):
    __slots__ = ()

    def __init__(self, content: dict[str, Any], design: Design) -> None:
        checked = self._checked(_experiment(parse(emit(content))))
        _project(design, checked)
        object.__setattr__(self, "_content", checked._content)
        object.__setattr__(self, "digest", checked.digest)


def read_design(raw: str | bytes) -> Design:
    envelope = obj(parse(raw), "content digest")
    value = Design._checked(_design(envelope["content"]))
    equal(digest(envelope["digest"]), value.digest, "source-identity")
    return value


def read_experiment(raw: str | bytes, design: Design) -> Experiment:
    envelope = obj(parse(raw), "content digest")
    value = Experiment._checked(_experiment(envelope["content"]))
    equal(digest(envelope["digest"]), value.digest, "source-identity")
    _project(design, value)
    return value


def _ordered(values: dict[Any, Any]) -> list[Any]:
    return [values[key] for key in sorted(values)]


def _equations(states: list[Any], reactions: list[Any]) -> list[dict[str, Any]]:
    terms: dict[str, list[dict[str, Any]]] = {state["id"]: [] for state in states}
    for reaction in reactions:
        for update in reaction["updates"]:
            terms[update["state"]].append(
                {"reaction": reaction["id"], "weight": update["delta"]}
            )
    return [{"state": state, "terms": entries} for state, entries in terms.items()]


def _model(value: Any) -> dict[str, Any]:
    value = obj(
        value,
        "schema_version time_unit compartment states parameters reactions equations observables interventions capabilities",
    )
    equal(value["schema_version"], VERSION, "capability")
    equal(value["time_unit"], "s")
    dual = _capabilities(value["capabilities"])
    _compartment(value["compartment"])
    states = _states(value["states"], fir=True)
    params = _parameters(value["parameters"], declarations=True, assignments=True)
    reactions = _reactions(value["reactions"], states, params, fir=True, dual=dual)
    obs = _observables(value["observables"])
    schedule = _schedule(value["interventions"])
    _coverage(states, obs, schedule, dual)
    for row in schedule.values():
        row["additions"].sort(key=lambda term: term["state"])
    value.update(
        states=_ordered(states),
        parameters=_ordered(params),
        reactions=_ordered(reactions),
        observables=_ordered(obs),
        interventions=_ordered(schedule),
    )
    eqs = []
    for row in array(value["equations"]):
        row = obj(row, "state terms")
        identifier(row["state"])
        row["terms"] = _ordered(_deltas(row["terms"], "reaction", "weight"))
        eqs.append(row)
    expected = _equations(value["states"], value["reactions"]) if dual else []
    equal(_ordered(index(eqs, "state")), expected, "source-identity")
    value["equations"] = expected
    return dict(value)


def _project(design: Design, experiment: Experiment) -> dict[str, Any]:
    if type(design) is not Design or type(experiment) is not Experiment:
        fail("verified Design and Experiment required", "source-identity")
    d, e = design.content, experiment.content
    equal(e["design"], design.reference, "source-identity")
    values = {row["id"]: row["value"] for row in e["parameters"]}
    counts = {row["state"]: row["count"] for row in e["initial_counts"]}
    if values.keys() != {row["id"] for row in d["parameters"]} or counts.keys() != {
        row["id"] for row in d["states"]
    }:
        fail(
            "assignments must cover exactly the Design declarations", "source-identity"
        )
    states = sorted(
        (row | {"initial_count": counts[row["id"]]} for row in d["states"]),
        key=lambda row: row["id"],
    )
    reactions = sorted(d["reactions"], key=lambda row: row["id"])
    dual = d["capabilities"]["ode"]
    for row in reactions:
        row["updates"], row["deterministic_flux"] = _derived_reaction(row, dual)
    return _model(
        {
            "schema_version": VERSION,
            "time_unit": "s",
            "compartment": d["compartment"],
            "states": states,
            "parameters": [
                row | {"value": values[row["id"]]} for row in d["parameters"]
            ],
            "reactions": reactions,
            "equations": _equations(states, reactions) if dual else [],
            "observables": e["observables"],
            "interventions": e["interventions"],
            "capabilities": d["capabilities"],
        }
    )


@dataclass(frozen=True, slots=True, init=False)
class FIR:
    identity_bytes: bytes
    digest: str
    _sources: bytes | None

    def __init__(self) -> None:
        fail("use compile_experiment or read_fir")

    @classmethod
    def _checked(cls, model: dict[str, Any], sources: dict[str, Any] | None) -> FIR:
        identity = canonical_bytes(
            {"domain": "fenix.fir", "canonicalization_version": VERSION, "model": model}
        )
        result = object.__new__(cls)
        object.__setattr__(result, "identity_bytes", identity)
        object.__setattr__(result, "digest", sha(identity))
        object.__setattr__(
            result,
            "_sources",
            canonical_bytes(sources) if sources is not None else None,
        )
        return result

    @property
    def model(self) -> dict[str, Any]:
        return dict(obj_snapshot(self.identity_bytes)["model"])

    @property
    def sources(self) -> dict[str, Any] | None:
        """Return the declared producer references, separate from FIR identity."""
        return None if self._sources is None else obj_snapshot(self._sources)

    def to_json(self) -> bytes:
        return emit({"model": self.model, "provenance": self.sources})


def compile_experiment(design: Design, experiment: Experiment) -> FIR:
    model = _project(design, experiment)
    return FIR._checked(
        model, {"design": design.reference, "experiment": experiment.reference}
    )


def read_fir(
    raw: str | bytes,
    *,
    design: Design | None = None,
    experiment: Experiment | None = None,
    expected_digest: str | None = None,
) -> FIR:
    """Validate FIR mathematics and the shape of any producer claims.

    Supply both source documents to verify exact producer correspondence.
    An expected digest authenticates only the canonical mathematical identity.
    """
    value = parse(raw)
    if type(value) is dict and type(value.get("model")) is dict:
        version = value["model"].get("schema_version")
        if type(version) is str:
            equal(version, VERSION, "capability")
    value = obj(value, "model provenance")
    model = _model(value["model"])
    provenance = value["provenance"]
    if provenance is not None:
        provenance = obj(provenance, "design experiment")
        for item in provenance.values():
            _reference(item)
    result = FIR._checked(model, provenance)
    if design is not None or experiment is not None:
        if design is None or experiment is None:
            fail("both source documents are required", "source-identity")
        expected = compile_experiment(design, experiment)
        equal(result.sources, expected.sources, "source-identity")
        equal(result.identity_bytes, expected.identity_bytes, "source-identity")
    if expected_digest is not None:
        equal(result.digest, digest(expected_digest), "source-identity")
    return result
