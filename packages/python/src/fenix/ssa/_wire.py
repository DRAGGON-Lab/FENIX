"""P05 closed wire validation and field-specific number decoding."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Never

from fenix.bioir._content import BioIRValidationError
from fenix.bioir._json import _number, _NumberToken, _parse_json_tokens

VERSION = "0.4.0"
RECORD_VERSION = "0.1.0"
MAX_COUNT = (1 << 53) - 1
MAX_U64 = (1 << 64) - 1
PROFILE = "python-direct-ssa/0.1.0"
PROFILES = (PROFILE, "julia-direct-ssa/0.1.0")
STREAM = "fenix.p05.philox4x32-10.v1"


class SSAError(ValueError):
    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


def fail(message: str, category: str = "input") -> Never:
    raise SSAError(category, message)


def parse(raw: str | bytes) -> Any:
    try:
        return _parse_json_tokens(raw)
    except (BioIRValidationError, TypeError, RecursionError) as exc:
        fail(str(exc))


def emit(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        fail(str(exc))


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def obj(value: Any, fields: str) -> dict[str, Any]:
    if type(value) is not dict or value.keys() != set(fields.split()):
        fail(f"expected object with fields: {fields}")
    return value


def array(value: Any) -> list[Any]:
    if type(value) is not list:
        fail("expected array")
    return value


def match(value: Any, pattern: str) -> str:
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        fail(f"expected text matching {pattern}")
    return value


def identifier(value: Any) -> str:
    return match(value, r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def digest(value: Any) -> str:
    return match(value, "[0-9a-f]{64}")


def equal(value: Any, expected: Any, category: str = "input") -> None:
    if type(value) is not type(expected) or value != expected:
        fail(f"expected {expected!r}", category)


def integer(value: Any, low: int = 0, high: int = MAX_COUNT) -> int:
    if isinstance(value, _NumberToken) and re.fullmatch(r"0|-?[1-9][0-9]{0,19}", value):
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        fail(f"expected exact integer in {low}..{high}")
    return value


def number(value: Any, *, positive: bool = False) -> float:
    try:
        if isinstance(value, _NumberToken):
            value = _number(value, "", "p03")
        if type(value) not in (int, float):
            fail("expected binary64 number")
        decoded = float(value)
    except (BioIRValidationError, OverflowError) as exc:
        fail(str(exc))
    if not math.isfinite(decoded) or decoded < 0 or (positive and decoded == 0):
        fail("number outside supported binary64 range")
    return decoded


def index(
    rows: list[dict[str, Any]], key: str, *, nonempty: bool = False
) -> dict[Any, Any]:
    indexed = {row[key]: row for row in rows}
    if len(indexed) != len(rows) or (nonempty and not rows):
        fail(f"invalid or duplicate {key} declarations")
    return indexed
