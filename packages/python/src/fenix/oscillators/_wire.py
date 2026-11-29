"""Raw number policies and validation of the four bundled P10 schemas."""

from __future__ import annotations

import json
import math
import re
from decimal import Decimal
from functools import lru_cache
from importlib.resources import files
from typing import Any, Literal

from fenix.bioir import BioIRValidationError
from fenix.bioir._json import _number, pointer
from fenix.results import ResultValidationError, _emit, _Number, _parse

VERSION = "0.3.0"
SINGLE = "repressilator.single_cell.v1"
THREE = "repressilator.three_strain.v1"
PYTHON = "python-scipy-oscillator-ode/0.1.0"
JULIA = "julia-sciml-oscillator-ode/0.1.0"

Policy = Literal["source", "fir", "result", "manifest"]


class OscillatorValidationError(ValueError):
    """A validation failure with a category and an artifact-relative JSON Pointer."""

    def __init__(self, category: str, path: str, message: str = "") -> None:
        self.category, self.path = category, path
        super().__init__(f"{category} at {path}: {message}")


def require(ok: object, category: str, path: str, message: str = "") -> None:
    if not ok:
        raise OscillatorValidationError(category, path, message)


def text(raw: str | bytes) -> str:
    if type(raw) is bytes:
        try:
            return raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise OscillatorValidationError("INVALID_UNICODE", "") from error
    if type(raw) is str:
        return raw
    raise TypeError("require JSON text or immutable UTF-8 bytes")


def decode(raw: str | bytes, policy: Policy) -> Any:
    def visit(node: Any, at: str) -> Any:
        population = policy == "source" and re.fullmatch(
            r"/content/populations/[0-9]+/value", at
        )
        exact = policy == "manifest" and (
            at
            in {
                "/execution/max_nfev",
                "/evaluations/nfev",
                "/backend/solver/options/maxiters",
                "/sources/design/revision",
                "/sources/experiment/revision",
            }
            or at.startswith("/backend/evaluations/")
        )
        if population or exact:
            require(
                isinstance(node, _Number)
                and re.fullmatch(r"-?(?:0|[1-9][0-9]*)", node.token),
                "INTEGER_TOKEN",
                at,
            )
        if isinstance(node, _Number):
            if exact:
                # Decimal conversion keeps arbitrarily large counters exact.
                return int(Decimal(node.token))
            return _number(node.token, at, "p01" if policy == "source" else "p03")
        if type(node) is dict:
            return {key: visit(value, pointer(at, key)) for key, value in node.items()}
        if type(node) is list:
            return [
                visit(value, pointer(at, index)) for index, value in enumerate(node)
            ]
        return node

    try:
        return visit(_parse(text(raw), ""), "")
    except (BioIRValidationError, ResultValidationError) as error:
        category = "JSON_SYNTAX" if error.category == "JSON" else error.category
        raise OscillatorValidationError(category, error.path) from error


def encode(data: Any) -> str:
    def check(node: Any, at: str) -> None:
        if type(node) is dict:
            for key, value in node.items():
                require(type(key) is str, "SCHEMA", at)
                check(value, pointer(at, key))
        elif type(node) is list:
            for index, value in enumerate(node):
                check(value, pointer(at, index))
        elif type(node) is float:
            require(math.isfinite(node), "NUMBER_RANGE", at)
        else:
            require(type(node) in (str, int, bool, type(None)), "SCHEMA", at)

    check(data, "")
    return _emit(data)


def same(a: Any, b: Any) -> bool:
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if type(a) is dict and type(b) is dict:
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if type(a) is list and type(b) is list:
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


@lru_cache(maxsize=4)
def contract(name: str) -> dict[str, Any]:
    resource = files("fenix.oscillators").joinpath(
        "schemas", f"{name}-oscillator.schema.json"
    )
    return dict(json.loads(resource.read_bytes()))


def fir_schema(template: str) -> dict[str, Any]:
    for branch in contract("fir")["oneOf"]:
        if branch["properties"]["model"]["properties"]["template"]["const"] == template:
            return dict(branch)
    raise OscillatorValidationError("UNSUPPORTED_TEMPLATE", "/model/template")


def validate(name: str, value: Any, *, template: str | None = None) -> None:
    """Validate the finite subset of Draft 7 used by the approved schemas."""
    root = contract(name)

    def resolve(schema: dict[str, Any]) -> dict[str, Any]:
        ref = schema.get("$ref")
        if ref is None:
            return schema
        if not ref.startswith("#/definitions/"):
            raise RuntimeError("external schema resolution is forbidden")
        return dict(root["definitions"][ref.removeprefix("#/definitions/")])

    def valid(schema: dict[str, Any], node: Any, path: str) -> bool:
        try:
            visit(schema, node, path)
        except OscillatorValidationError:
            return False
        return True

    def one_of(branches: list[dict[str, Any]], node: Any, path: str) -> None:
        branches = [resolve(branch) for branch in branches]
        if type(node) is dict:
            # A shared literal discriminator with exactly one matching branch
            # proves exclusivity without walking the other template branches.
            for key in ("kind", "template", "role", "id", "state", "profile"):
                constants = [
                    branch.get("properties", {}).get(key, {}) for branch in branches
                ]
                if all("const" in prop for prop in constants) and key in node:
                    branches = [
                        branch
                        for branch, prop in zip(branches, constants, strict=True)
                        if same(node[key], prop["const"])
                    ]
                    require(branches, "SCHEMA", pointer(path, key))
                    if len(branches) == 1:
                        visit(branches[0], node, path)
                        return
        errors = []
        passes = 0
        for branch in branches:
            try:
                visit(branch, node, path)
            except OscillatorValidationError as error:
                errors.append(error)
            else:
                passes += 1
        if not passes and errors:
            raise max(errors, key=lambda error: error.path.count("/"))
        require(passes == 1, "SCHEMA", path)

    def visit(schema: dict[str, Any], node: Any, path: str) -> None:
        schema = resolve(schema)
        if "oneOf" in schema:
            one_of(schema["oneOf"], node, path)
        if "const" in schema:
            require(same(node, schema["const"]), "SCHEMA", path)
        if "enum" in schema:
            # Exact reaction/equation AST violations belong to the collection.
            enum_path = (
                path.rsplit("/", 1)[0]
                if path.startswith(("/model/reactions/", "/model/equations/"))
                else path
            )
            require(
                any(same(node, item) for item in schema["enum"]), "SCHEMA", enum_path
            )
        if "type" in schema:
            numeric = type(node) in (int, float)
            accepted = {
                "object": type(node) is dict,
                "array": type(node) is list,
                "string": type(node) is str,
                "boolean": type(node) is bool,
                "null": node is None,
                "number": numeric,
                "integer": type(node) is int
                or type(node) is float
                and node.is_integer(),
            }
            types = schema["type"]
            if isinstance(types, str):
                types = [types]
            require(any(accepted[kind] for kind in types), "SCHEMA", path)
        if type(node) is dict:
            props = schema.get("properties", {})
            for key in schema.get("required", ()):
                require(key in node, "SCHEMA", pointer(path, key))
            for key, item in node.items():
                at = pointer(path, key)
                require(
                    key in props or schema.get("additionalProperties", True),
                    "SCHEMA",
                    at,
                )
                if key in props:
                    visit(props[key], item, at)
        if type(node) is list:
            require(
                schema.get("minItems", 0)
                <= len(node)
                <= schema.get("maxItems", math.inf),
                "SCHEMA",
                path,
            )
            if schema.get("uniqueItems"):
                fingerprints = {json.dumps(item, sort_keys=True) for item in node}
                require(len(fingerprints) == len(node), "SCHEMA", path)
            if "items" in schema:
                for index, item in enumerate(node):
                    visit(schema["items"], item, pointer(path, index))
            if "contains" in schema:
                require(
                    any(valid(schema["contains"], item, path) for item in node),
                    "SCHEMA",
                    path,
                )
        if type(node) is str:
            require(
                schema.get("minLength", 0)
                <= len(node)
                <= schema.get("maxLength", math.inf)
                and (
                    "pattern" not in schema
                    or re.search(schema["pattern"], node) is not None
                ),
                "SCHEMA",
                path,
            )
        if type(node) in (int, float):
            require(
                schema.get("minimum", -math.inf)
                <= node
                <= schema.get("maximum", math.inf)
                and schema.get("exclusiveMinimum", -math.inf) < node,
                "SCHEMA",
                path,
            )
        for branch in schema.get("allOf", ()):
            visit(branch, node, path)
        if "if" in schema:
            visit(
                schema.get("then" if valid(schema["if"], node, path) else "else", {}),
                node,
                path,
            )
        if "not" in schema:
            require(not valid(schema["not"], node, path), "SCHEMA", path)

    visit(fir_schema(template) if template is not None else root, value, "")
