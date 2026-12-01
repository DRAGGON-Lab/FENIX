"""Declarative equations and named, unit-bearing bindings."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class PortRef:
    """An explicit endpoint, or a network-local endpoint when owner_id is None."""

    owner_id: str | None
    component_id: str
    port_id: str


type Binding = PortRef | tuple[int | float, str]


@dataclass(frozen=True, slots=True, init=False)
class Params:
    """Bind equation names to ports or explicit (value, unit) pairs."""

    bindings: Mapping[str, Binding]

    def __init__(self, **bindings: Binding) -> None:
        for name, binding in bindings.items():
            if type(binding) is PortRef:
                continue
            if (
                type(binding) is not tuple
                or len(binding) != 2
                or type(binding[0]) not in (int, float)
                or type(binding[1]) is not str
            ):
                raise TypeError(f"{name!r} requires a PortRef or a (value, unit) pair")
        object.__setattr__(self, "bindings", MappingProxyType(bindings))


type Operand = _Arithmetic | int | float


class _Arithmetic:
    __slots__ = ()

    def __add__(self, other: Operand) -> _Expression:
        return _Expression("+", self, other)

    def __radd__(self, other: Operand) -> _Expression:
        return _Expression("+", other, self)

    def __sub__(self, other: Operand) -> _Expression:
        return _Expression("-", self, other)

    def __rsub__(self, other: Operand) -> _Expression:
        return _Expression("-", other, self)

    def __mul__(self, other: Operand) -> _Expression:
        return _Expression("*", self, other)

    def __rmul__(self, other: Operand) -> _Expression:
        return _Expression("*", other, self)

    def __truediv__(self, other: Operand) -> _Expression:
        return _Expression("/", self, other)

    def __rtruediv__(self, other: Operand) -> _Expression:
        return _Expression("/", other, self)

    def __pow__(self, other: Operand) -> _Expression:
        return _Expression("**", self, other)

    def __rpow__(self, other: Operand) -> _Expression:
        return _Expression("**", other, self)

    def __neg__(self) -> _Expression:
        return _Expression("-", 0, self)


@dataclass(frozen=True, slots=True)
class Symbol(_Arithmetic):
    """A named reference to a binding in Params."""

    name: str

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name:
            raise TypeError("Symbol requires a nonempty string name")


@dataclass(frozen=True, slots=True)
class _Expression(_Arithmetic):
    operator: str
    left: Operand
    right: Operand

    def __post_init__(self) -> None:
        for operand in (self.left, self.right):
            if type(operand) not in (Symbol, _Expression, int, float):
                raise TypeError(
                    "equation operands must be symbols, expressions or numbers"
                )


@dataclass(frozen=True, slots=True)
class HillRepressed:
    """basal + induced / (1 + (input / threshold)**hill_n) - decay * output."""


@dataclass(frozen=True, slots=True)
class LinearWithDecay:
    """rate * input - decay * output."""


@dataclass(frozen=True, slots=True)
class HillTranscription:
    """Hill-repressed RNA production from a DNA template."""


@dataclass(frozen=True, slots=True)
class Translation:
    """Linear protein production from a transcript amount."""


@dataclass(frozen=True, slots=True)
class Decay:
    """First-order loss of the owning molecule."""


_INPUT, _OUTPUT, _DECAY = (Symbol(name) for name in ("input", "output", "decay"))
_HILL = (
    Symbol("basal")
    + Symbol("induced") / (1 + (_INPUT / Symbol("threshold")) ** Symbol("hill_n"))
    - _DECAY * _OUTPUT
)
_TRANSLATION = Symbol("rate") * _INPUT
_LINEAR = _TRANSLATION - _DECAY * _OUTPUT
