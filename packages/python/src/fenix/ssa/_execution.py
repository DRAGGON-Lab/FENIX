"""Native P05 direct method and its counter-based random stream."""

from __future__ import annotations

import hashlib
import itertools
import math
import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from ._model import FIR
from ._wire import (
    MAX_COUNT,
    MAX_U64,
    PROFILE,
    PROFILES,
    RECORD_VERSION,
    STREAM,
    SSAError,
    array,
    equal,
    fail,
    integer,
    match,
    number,
    obj,
    parse,
)


def _grid(values: Iterable[Any]) -> tuple[float, ...]:
    grid = tuple(number(value) for value in values)
    if not grid or any(first >= second for first, second in itertools.pairwise(grid)):
        fail("observation times must be nonempty and strictly increasing")
    return grid


@dataclass(frozen=True, slots=True, init=False)
class SSAExecutionSpec:
    observation_times: tuple[float, ...]
    replicate_count: int
    max_events: int
    root_seed: str
    profile: str

    def __init__(
        self,
        observation_times: Iterable[float],
        replicate_count: int,
        max_events: int,
        root_seed: str,
        *,
        profile: str = PROFILE,
    ) -> None:
        if profile not in PROFILES:
            fail("unsupported SSA profile", "capability")
        object.__setattr__(self, "profile", profile)
        object.__setattr__(self, "observation_times", _grid(observation_times))
        object.__setattr__(self, "replicate_count", integer(replicate_count, 1))
        object.__setattr__(self, "max_events", integer(max_events, 0, MAX_U64))
        object.__setattr__(self, "root_seed", match(root_seed, "[0-9a-f]{32}"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "SSAExecutionSpec",
            "schema_version": RECORD_VERSION,
            "profile": self.profile,
            "observation_times": list(self.observation_times),
            "replicate_count": self.replicate_count,
            "max_events": self.max_events,
            "root_seed": self.root_seed,
        }


def _spec(raw: Any) -> SSAExecutionSpec:
    raw = obj(
        raw,
        "kind schema_version profile observation_times replicate_count max_events root_seed",
    )
    equal(raw["kind"], "SSAExecutionSpec")
    equal(raw["schema_version"], RECORD_VERSION, "capability")
    return SSAExecutionSpec(
        array(raw["observation_times"]),
        integer(raw["replicate_count"], 1),
        integer(raw["max_events"], 0, MAX_U64),
        raw["root_seed"],
        profile=raw["profile"],
    )


def read_execution_spec(raw: str | bytes) -> SSAExecutionSpec:
    return _spec(parse(raw))


def _key(seed: str, profile: str) -> tuple[int, int]:
    return struct.unpack(
        "<II",
        hashlib.sha256(
            STREAM.encode() + b"\0" + profile.encode() + b"\0" + bytes.fromhex(seed)
        ).digest()[:8],
    )


_WORD_MASK = (1 << 32) - 1


def _philox(
    counter: tuple[int, int, int, int], key: tuple[int, int]
) -> tuple[int, int, int, int]:
    a, b, c, d = counter
    k0, k1 = key
    for _ in range(10):
        left, right = 0xD2511F53 * a, 0xCD9E8D57 * c
        a, b, c, d = (
            (right >> 32) ^ b ^ k0,
            right & _WORD_MASK,
            (left >> 32) ^ d ^ k1,
            left & _WORD_MASK,
        )
        k0 = (k0 + 0x9E3779B9) & _WORD_MASK
        k1 = (k1 + 0xBB67AE85) & _WORD_MASK
    return a, b, c, d


class _Stream:
    def __init__(self, key: tuple[int, int], replicate: int) -> None:
        self.key = key
        self.replicate = replicate & _WORD_MASK, replicate >> 32
        self.block = 0
        self.pending: float | None = None

    def draw(self) -> float:
        if self.pending is not None:
            answer, self.pending = self.pending, None
            return answer
        if self.block > MAX_U64:
            fail("Philox counter exhausted", "rng-exhaustion")
        a, b, c, d = _philox(
            (self.block & _WORD_MASK, self.block >> 32, *self.replicate), self.key
        )
        self.block += 1
        self.pending = _uniform(c, d)
        return _uniform(a, b)


def _uniform(high: int, low: int) -> float:
    r = (high << 32) | low
    return ((r >> 12) + 0.5) * 2.0**-52


def _units(value: float) -> int:
    if not math.isfinite(value):
        fail("nonfinite hazard", "numerical-arithmetic")
    numerator, denominator = value.as_integer_ratio()
    return numerator << (1075 - denominator.bit_length())


def _rounded_total(total: int) -> float:
    shift = max(total.bit_length() - 53, 0)
    significand = total >> shift
    if shift:
        tail = total - (significand << shift)
        half = 1 << (shift - 1)
        significand += int(tail > half or (tail == half and significand % 2 == 1))
    try:
        return math.ldexp(float(significand), shift - 1074)
    except OverflowError:
        fail("nonfinite total hazard", "numerical-arithmetic")


def _select(hazards: list[int], total: int, uniform: float) -> int:
    numerator, denominator = uniform.as_integer_ratio()
    threshold = numerator * total
    cumulative = 0
    for i, hazard in enumerate(hazards):
        cumulative += hazard
        if cumulative * denominator > threshold:
            return i
    fail("selection fell outside cumulative hazard", "numerical-arithmetic")


Changes = tuple[tuple[int, int], ...]
Rows = tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class _Kernel:
    state_ids: tuple[str, ...]
    initial: tuple[int, ...]
    observable_ids: tuple[str, ...]
    observed: tuple[int, ...]
    channels: tuple[tuple[float, int | None, Changes], ...]
    schedule: tuple[tuple[float, Changes], ...]


def _kernel(fir: FIR) -> _Kernel:
    model = fir.model
    names = tuple(row["id"] for row in model["states"])
    ix = {name: i for i, name in enumerate(names)}
    rates = {row["id"]: float(row["value"]) for row in model["parameters"]}
    return _Kernel(
        names,
        tuple(row["initial_count"] for row in model["states"]),
        tuple(row["id"] for row in model["observables"]),
        tuple(ix[row["state"]] for row in model["observables"]),
        tuple(
            (
                rates[row["microscopic_rate"]],
                ix[row["reactants"][0]["state"]] if row["reactants"] else None,
                tuple((ix[term["state"]], term["delta"]) for term in row["updates"]),
            )
            for row in model["reactions"]
        ),
        tuple(
            (
                float(row["time"]),
                tuple((ix[term["state"]], term["count"]) for term in row["additions"]),
            )
            for row in model["interventions"]
        ),
    )


def _apply(counts: list[int], changes: Changes) -> None:
    updated = [(i, counts[i] + delta) for i, delta in changes]
    if any(not 0 <= count <= MAX_COUNT for _, count in updated):
        fail("update outside molecular count range", "count-range")
    for i, count in updated:
        counts[i] = count


class SSAExecutionError(SSAError):
    def __init__(
        self, cause: SSAError, replicate: int, clock: float, applied_events: int
    ) -> None:
        super().__init__(cause.category, str(cause))
        self.replicate = replicate
        self.last_clock = clock
        self.applied_events = applied_events


def _replicate(
    kernel: _Kernel, spec: SSAExecutionSpec, replicate: int, draw: Callable[[], float]
) -> tuple[Rows, int]:
    grid, counts = spec.observation_times, list(kernel.initial)
    horizon = grid[-1]
    now, events, next_addition, sample = 0.0, 0, 0, 0
    rows: list[tuple[int, ...]] = []
    try:
        while True:
            while sample < len(grid) and grid[sample] == now:
                rows.append(tuple(counts))
                sample += 1
            if sample == len(grid):
                return tuple(rows), events

            schedule = kernel.schedule
            addition = (
                schedule[next_addition][0]
                if next_addition < len(schedule)
                else math.inf
            )
            hazards = [
                _units(rate if reactant is None else rate * counts[reactant])
                for rate, reactant, _ in kernel.channels
            ]
            total = sum(hazards)
            candidate = math.inf
            if total:
                rounded = _rounded_total(total)
                wait = -math.log(draw()) / rounded
                candidate = now + wait
                if not math.isfinite(candidate) or wait <= 0 or candidate <= now:
                    fail(
                        "nonfinite or nonadvancing stochastic clock",
                        "numerical-arithmetic",
                    )

            boundary = min(candidate, addition, horizon)
            while sample < len(grid) and grid[sample] < boundary:
                rows.append(tuple(counts))
                sample += 1
            if addition == boundary:
                _apply(counts, schedule[next_addition][1])
                next_addition += 1
            elif candidate == boundary:
                if events == spec.max_events:
                    fail("reaction budget exhausted", "resource-exhaustion")
                channel = _select(hazards, total, draw())
                _apply(counts, kernel.channels[channel][2])
                events += 1
            now = boundary
    except SSAError as exc:
        raise SSAExecutionError(exc, replicate, now, events) from exc


@dataclass(frozen=True, slots=True)
class SSAResult:
    observation_times: tuple[float, ...]
    state_ids: tuple[str, ...]
    observable_ids: tuple[str, ...]
    counts: tuple[Rows, ...]
    observables: tuple[Rows, ...]
    reaction_counts: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "SSAResult",
            "schema_version": RECORD_VERSION,
            "observation_times": self.observation_times,
            "state_ids": self.state_ids,
            "observable_ids": self.observable_ids,
            "replicates": [
                {"id": i, "counts": rows, "observables": self.observables[i]}
                for i, rows in enumerate(self.counts)
            ],
        }


def _binary64_environment() -> None:
    # Detect process changes to rounding, denormals or flush-to-zero before draws.
    half = 2.0**-53
    minimum = float.fromhex("0x0.0000000000001p-1022")
    one = float(1)
    if (
        one + half != one
        or one - half / 2 != one
        or (one + 2 * half) + half != one + 4 * half
    ):
        fail("SSA requires binary64 round-to-nearest ties-to-even", "capability")
    if minimum == 0 or minimum * 2 == 0 or math.ldexp(one, -1022) * 0.5 == 0:
        fail("SSA requires gradual underflow", "capability")


def solve_ssa(fir: FIR, spec: SSAExecutionSpec) -> SSAResult:
    if type(fir) is not FIR:
        fail("verified P05 FIR required", "capability")
    if type(spec) is not SSAExecutionSpec or spec.profile != PROFILE:
        fail("native Python SSA execution settings required", "capability")
    _binary64_environment()
    kernel = _kernel(fir)
    key = _key(spec.root_seed, spec.profile)
    counts, events, observed = [], [], []
    for replicate in range(spec.replicate_count):
        rows, count = _replicate(kernel, spec, replicate, _Stream(key, replicate).draw)
        counts.append(rows)
        events.append(count)
        observed.append(tuple(tuple(row[i] for i in kernel.observed) for row in rows))
    return SSAResult(
        spec.observation_times,
        kernel.state_ids,
        kernel.observable_ids,
        tuple(counts),
        tuple(observed),
        tuple(events),
    )
