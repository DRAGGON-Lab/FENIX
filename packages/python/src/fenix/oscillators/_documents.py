"""Immutable P10 source snapshots, mathematical FIR and producer verification."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Self, cast

import rfc8785

from fenix.results import _freeze, _thaw

from ._binding import (
    Bindings,
    design_bindings,
    experiment_assignments,
    state_owner,
    state_scope,
    unique,
)
from ._wire import (
    SINGLE,
    THREE,
    VERSION,
    OscillatorValidationError,
    decode,
    encode,
    fir_schema,
    require,
    same,
    text,
    validate,
)

_SORTED_COLLECTIONS = {
    "states": "id",
    "parameters": "id",
    "reactions": "id",
    "equations": "state",
    "observables": "id",
    "assumptions": None,
}
_SYMBOL_KEYS = {
    "owners": "fir_owner",
    "states": "fir_state",
    "parameters": "fir_parameter",
    "reactions": "fir_reaction",
}


@dataclass(frozen=True, slots=True, init=False)
class Blob:
    _text: str
    _data: Any

    def __init__(self) -> None:
        raise TypeError("use a validating factory")

    @classmethod
    def _store(cls, raw: str | bytes, data: Any) -> Self:
        instance = object.__new__(cls)
        object.__setattr__(instance, "_text", text(raw))
        object.__setattr__(instance, "_data", _freeze(data))
        return instance

    def to_dict(self) -> dict[str, Any]:
        """Return an independent copy of the validated artifact."""
        return cast(dict[str, Any], _thaw(self._data))

    def to_json(self) -> str:
        """Return original transport text."""
        return self._text

    def to_bytes(self) -> bytes:
        """Return exact UTF-8 transport bytes."""
        return self._text.encode("utf-8")


@dataclass(frozen=True, slots=True, init=False)
class Source(Blob):
    @property
    def digest(self) -> str:
        return cast(str, self._data["digest"])

    @property
    def reference(self) -> dict[str, Any]:
        content = self._data["content"]
        return {
            "id": content["id"],
            "revision": int(content["revision"]),
            "digest": self.digest,
        }

    def canonical_content_bytes(self) -> bytes:
        """Return JCS scientific content, excluding envelope digest and metadata."""
        return rfc8785.dumps(_thaw(self._data["content"]))


def _members(node: Any) -> dict[str, Any]:
    require(type(node) is dict, "SCHEMA", "")
    return cast(dict[str, Any], node)


def _dispatch_source(data: dict[str, Any], kind: str) -> None:
    content = data.get("content")
    if type(content) is not dict:
        raise OscillatorValidationError("SCHEMA", "/content")
    require(content.get("kind") == kind, "SOURCE_KIND", "/content/kind")
    require(
        content.get("schema_version") == VERSION,
        "UNSUPPORTED_VERSION",
        "/content/schema_version",
    )
    if kind == "Design":
        require(
            content.get("template") in (SINGLE, THREE),
            "UNSUPPORTED_TEMPLATE",
            "/content/template",
        )


def _source(raw: str | bytes, kind: str, expected_digest: str | None) -> dict[str, Any]:
    data = _members(decode(raw, "source"))
    _dispatch_source(data, kind)
    validate("bioir", data)
    actual = hashlib.sha256(rfc8785.dumps(data["content"])).hexdigest()
    require(actual == data["digest"], "SOURCE_DIGEST", "/digest")
    if expected_digest is not None:
        require(actual == expected_digest, "SOURCE_DIGEST", "/digest")
    return data


def _predecessor(current: Source, previous: Source | None) -> None:
    if previous is None:
        return
    require(type(current) is type(previous), "REVISION", "/previous")
    a, b = current.reference, previous.reference
    require(a["id"] == b["id"], "REVISION", "/content/id")
    require(
        a["digest"] == b["digest"] or a["revision"] > b["revision"],
        "REVISION",
        "/content/revision",
    )


def _envelope(content: dict[str, Any], metadata: dict[str, Any] | None) -> str:
    envelope: dict[str, Any] = {"content": content}
    if metadata is not None:
        envelope["metadata"] = metadata
    clean = decode(encode(envelope), "source")
    envelope["digest"] = hashlib.sha256(rfc8785.dumps(clean["content"])).hexdigest()
    return encode(envelope)


@dataclass(frozen=True, slots=True, init=False)
class Design(Source):
    """One committed, immutable P10 Design and its original transport bytes."""

    @classmethod
    def from_json(
        cls,
        raw: str | bytes,
        *,
        expected_digest: str | None = None,
        previous: Design | None = None,
    ) -> Design:
        data = _source(raw, "Design", expected_digest)
        design_bindings(data["content"])
        design = cls._store(raw, data)
        _predecessor(design, previous)
        return design

    @classmethod
    def from_content(
        cls,
        content: dict[str, Any],
        *,
        metadata: dict[str, Any] | None = None,
    ) -> Design:
        return cls.from_json(_envelope(content, metadata))

    def replace_content(self, content: dict[str, Any]) -> Design:
        return Design.from_json(
            _envelope(content, self.to_dict().get("metadata")),
            previous=self,
        )

    def with_metadata(self, metadata: dict[str, Any] | None) -> Design:
        return Design.from_json(
            _envelope(self.to_dict()["content"], metadata), previous=self
        )


@dataclass(frozen=True, slots=True, init=False)
class Experiment(Source):
    """A committed Experiment with its exact locally verified Design."""

    _design: Design

    @property
    def design(self) -> Design:
        return self._design

    @classmethod
    def from_json(
        cls,
        raw: str | bytes,
        *,
        design: Design,
        expected_digest: str | None = None,
        previous: Experiment | None = None,
    ) -> Experiment:
        if type(design) is not Design:
            raise TypeError("require a verified P10 Design")
        data = _source(raw, "Experiment", expected_digest)
        content = data["content"]
        require(
            same(content["design"], design.reference), "DESIGN_LINK", "/content/design"
        )
        experiment_assignments(content, design_bindings(design.to_dict()["content"]))
        experiment = cls._store(raw, data)
        object.__setattr__(experiment, "_design", design)
        _predecessor(experiment, previous)
        return experiment

    @classmethod
    def from_content(
        cls,
        content: dict[str, Any],
        *,
        design: Design,
        metadata: dict[str, Any] | None = None,
    ) -> Experiment:
        return cls.from_json(_envelope(content, metadata), design=design)

    def replace_content(
        self,
        content: dict[str, Any],
        *,
        design: Design | None = None,
    ) -> Experiment:
        return Experiment.from_json(
            _envelope(content, self.to_dict().get("metadata")),
            design=self.design if design is None else design,
            previous=self,
        )

    def with_metadata(self, metadata: dict[str, Any] | None) -> Experiment:
        return Experiment.from_json(
            _envelope(self.to_dict()["content"], metadata),
            design=self.design,
            previous=self,
        )


def _normalize(model: dict[str, Any]) -> dict[str, Any]:
    normalized = model.copy()
    for name, key in _SORTED_COLLECTIONS.items():
        if key is None:
            normalized[name] = sorted(
                model[name], key=lambda item: item.encode("utf-16-be")
            )
        else:
            normalized[name] = sorted(
                model[name], key=lambda item: item[key].encode("utf-16-be")
            )
    return normalized


def _read_fir(raw: str | bytes) -> dict[str, Any]:
    data = _members(decode(raw, "fir"))
    require(
        data.get("canonicalization_version") == VERSION,
        "UNSUPPORTED_VERSION",
        "/canonicalization_version",
    )
    model = data.get("model")
    if type(model) is not dict:
        raise OscillatorValidationError("SCHEMA", "/model")
    require(
        model.get("schema_version") == VERSION,
        "UNSUPPORTED_VERSION",
        "/model/schema_version",
    )
    template = model.get("template")
    require(template in (SINGLE, THREE), "UNSUPPORTED_TEMPLATE", "/model/template")
    validate("fir", data, template=template)
    unique(model["observables"], "id", "/model/observables")
    return data


def _compare_producer(actual: dict[str, Any], expected: dict[str, Any]) -> None:
    for key, value in expected["model"].items():
        require(
            same(actual["model"][key], value), "SOURCE_CORRESPONDENCE", "/model/" + key
        )
    provenance = actual["provenance"]
    require(provenance is not None, "SOURCE_CORRESPONDENCE", "/provenance")
    for key in ("design", "experiment"):
        require(
            same(provenance[key], expected["provenance"][key]),
            "SOURCE_CORRESPONDENCE",
            "/provenance/" + key,
        )
    for name, field in _SYMBOL_KEYS.items():
        left = {row[field]: row for row in provenance["symbol_map"][name]}
        right = {row[field]: row for row in expected["provenance"]["symbol_map"][name]}
        require(
            same(left, right), "SOURCE_CORRESPONDENCE", "/provenance/symbol_map/" + name
        )


@dataclass(frozen=True, slots=True, init=False)
class FIR(Blob):
    """Finite, validated oscillator mathematics and optional verified source linkage."""

    _normalized: Any
    _model_bytes: bytes
    _identity_bytes: bytes
    digest: str
    source_verified: bool

    @classmethod
    def _create(cls, raw: str | bytes, data: dict[str, Any], *, verified: bool) -> FIR:
        result = cls._store(raw, data)
        model = _normalize(data["model"])
        identity = rfc8785.dumps(
            {
                "domain": "fenix.fir",
                "canonicalization_version": VERSION,
                "model": model,
            }
        )
        object.__setattr__(result, "_normalized", _freeze(model))
        object.__setattr__(result, "_model_bytes", rfc8785.dumps(model))
        object.__setattr__(result, "_identity_bytes", identity)
        object.__setattr__(result, "digest", hashlib.sha256(identity).hexdigest())
        object.__setattr__(result, "source_verified", verified)
        return result

    @classmethod
    def from_json(
        cls, raw: str | bytes, *, experiment: Experiment | None = None
    ) -> FIR:
        """Validate standalone FIR, or verify every producer binding against sources."""
        data = _read_fir(raw)
        if experiment is not None:
            expected = compile_experiment(experiment)
            _compare_producer(
                {"model": _normalize(data["model"]), "provenance": data["provenance"]},
                {
                    "model": expected.normalized_model(),
                    "provenance": expected.to_dict()["provenance"],
                },
            )
        return cls._create(raw, data, verified=experiment is not None)

    def normalized_model(self) -> dict[str, Any]:
        """Return a fresh copy with exactly the six normative collections ordered."""
        return cast(dict[str, Any], _thaw(self._normalized))

    def model_bytes(self) -> bytes:
        return self._model_bytes

    def identity_bytes(self) -> bytes:
        return self._identity_bytes


def _symbol_map(bindings: Bindings) -> dict[str, Any]:
    return {
        "owners": [
            {"fir_owner": role, "source_owner": row["id"]}
            for role, row in sorted(bindings.owners.items())
        ],
        "states": [
            {"fir_state": state, "source_endpoint": endpoint}
            for state, endpoint in sorted(bindings.amounts.items())
        ],
        "parameters": [
            {"fir_parameter": role, "source_parameter": row["id"]}
            for role, row in sorted(bindings.parameters.items())
        ],
        "reactions": [row for _, row in sorted(bindings.reactions.items())],
    }


def compile_experiment(experiment: Experiment) -> FIR:
    """Revalidate the exact source pair and compile one source-verified P10 FIR."""
    if type(experiment) is not Experiment:
        raise TypeError("require a verified P10 Experiment")
    design = Design.from_json(experiment.design.to_bytes())
    experiment = Experiment.from_json(experiment.to_bytes(), design=design)
    d, e = design.to_dict()["content"], experiment.to_dict()["content"]
    bindings = design_bindings(d)
    assignments = experiment_assignments(e, bindings)
    template = d["template"]
    shape = fir_schema(template)["properties"]["model"]["properties"]
    community = template == THREE

    def state(row: tuple[str, float]) -> dict[str, Any]:
        name, initial = row
        owner = state_owner(name, community)
        return {
            "id": name,
            "owner": owner,
            "quantity": "molecular_count",
            "scope": state_scope(owner),
            "unit": "molecule",
            "initial": initial,
        }

    model = _normalize(
        {
            "schema_version": VERSION,
            "template": template,
            "time_unit": "s",
            "geometry": {
                role: owner["volume"] for role, owner in bindings.owners.items()
            },
            "populations": assignments.populations,
            "states": [state(row) for row in assignments.initials.items()],
            "parameters": [
                {
                    "id": role,
                    "value": assignments.parameters[role],
                    "unit": row["unit"],
                    "basis": row["basis"],
                }
                for role, row in bindings.parameters.items()
            ],
            "reactions": shape["reactions"]["items"]["enum"],
            "equations": shape["equations"]["items"]["enum"],
            "observables": assignments.observables,
            "assumptions": shape["assumptions"]["items"]["enum"],
            "capabilities": {"ode": True, "ssa": False},
        }
    )
    data = {
        "canonicalization_version": VERSION,
        "model": model,
        "provenance": {
            "design": {"schema_version": VERSION, **design.reference},
            "experiment": {"schema_version": VERSION, **experiment.reference},
            "symbol_map": _symbol_map(bindings),
        },
    }
    raw = encode(data)
    return FIR._create(raw, _read_fir(raw), verified=True)
