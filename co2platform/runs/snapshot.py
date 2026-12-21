"""The run copy as JSON (05 12.1 Nr. 2, I-18): calc input types to plain JSON values and back,
lossless, so a stored run can be calculated again without any mutable table.

Decimals become fixed-point text (format "f", no exponent, scale kept), datetimes and dates ISO
text, enums their value, tuples lists, dataclasses objects with every field. Reading goes by the
type hints of the dataclass, so the copy carries no type names.
"""

from __future__ import annotations

import dataclasses
import functools
import types
import typing
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any


def dump(value: object) -> Any:
    """A calc value as JSON value."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: dump(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, tuple | list):
        return [dump(item) for item in value]
    if value is None or isinstance(value, bool | int | str):
        return value
    raise TypeError(f"not part of a run copy: {type(value).__name__}")


@functools.cache
def _hints(cls: type) -> dict[str, Any]:
    return typing.get_type_hints(cls)


def load[T](cls: type[T], data: Any) -> T:
    """The value of type cls written by dump."""
    return typing.cast("T", _load(cls, data))


def _load(hint: Any, data: Any) -> Any:
    origin = typing.get_origin(hint)
    if origin is types.UnionType or origin is typing.Union:
        options = [a for a in typing.get_args(hint) if a is not type(None)]
        return None if data is None else _load(options[0], data)
    if origin is tuple:
        args = typing.get_args(hint)
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_load(args[0], item) for item in data)
        return tuple(_load(a, item) for a, item in zip(args, data, strict=True))
    if dataclasses.is_dataclass(hint) and isinstance(hint, type):
        hints = _hints(hint)
        return hint(
            **{f.name: _load(hints[f.name], data[f.name]) for f in dataclasses.fields(hint)}
        )
    if isinstance(hint, type) and issubclass(hint, Enum):
        return hint(data)
    if hint is Decimal:
        return Decimal(data)
    if hint is datetime:
        return datetime.fromisoformat(data)
    if hint is date:
        return date.fromisoformat(data)
    if hint in (bool, int, str):
        return data
    raise TypeError(f"not part of a run copy: {hint!r}")
