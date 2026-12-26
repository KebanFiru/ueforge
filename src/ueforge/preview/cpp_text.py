"""Reads placement values out of C++ text, and stops when they are not there instead of guessing."""

from __future__ import annotations

import re
from typing import List, Sequence, Tuple, Union

_NUM = r"\s*(-?[\d.]+)f?\s*"
_TOKENS = {"<num>": _NUM, "<vec>": r"\w*Vec(?:tor|3)\w*\(" + _NUM + "," + _NUM + "," + _NUM + r"\)",
           "<rot>": r"FRotator\(" + _NUM + "," + _NUM + "," + _NUM + r"\)"}
Value = Union[float, str]


class CppValueError(ValueError):
    pass


def _value(text: str) -> Value:
    try:
        return float(text)
    except (TypeError, ValueError):
        return text


class CppText:
    """`<num>`, `<vec>` (FVector/Vec3) and `<rot>` (FRotator) in a pattern stand for literals and give 1, 3 and 3 numbers."""

    def __init__(self, text: str, name: str) -> None:
        self.text = text
        self.name = name

    @staticmethod
    def _compile(pattern: str) -> "re.Pattern[str]":
        for token, expression in _TOKENS.items():
            pattern = pattern.replace(token, expression)
        return re.compile(pattern)

    def all(self, pattern: str) -> List[Tuple[Value, ...]]:
        return [tuple(_value(g) for g in m.groups()) for m in self._compile(pattern).finditer(self.text)]

    def find(self, pattern: str) -> Tuple[Value, ...]:
        match = self._compile(pattern).search(self.text)
        if not match:
            raise CppValueError(f"{self.name}: nothing matches {pattern}")
        return tuple(_value(g) for g in match.groups())

    def number(self, pattern: str) -> float:
        value = self.find(pattern)[0]
        if not isinstance(value, float):
            raise CppValueError(f"{self.name}: {pattern} found {value!r}, not a number")
        return value

    def has(self, pattern: str) -> bool:
        return self._compile(pattern).search(self.text) is not None

    def between(self, start: str, end: str) -> "CppText":
        first = self.text.find(start)
        last = self.text.find(end, first + len(start)) if first >= 0 else -1
        if last < 0:
            raise CppValueError(f"{self.name}: no text between {start!r} and {end!r}")
        return CppText(self.text[first:last], self.name)


def add(*vectors: Sequence[float]) -> Tuple[float, ...]:
    return tuple(sum(axis) for axis in zip(*vectors))


def scaled(vector: Sequence[float], factor: float) -> Tuple[float, ...]:
    return tuple(axis * factor for axis in vector)
