"""A lossless JSON codec for the notebook, an exercise request and a placement: what loads back has the same values
and the same types as what was stored (a ``Level``, not its int; a ``ThemeState``, not its string).

A notebook's themes are stored without the fields that hold their default (``_lean``): there is one for every theme of
the map, most of them untouched, and the whole notebook is read from the database on every tap. So the defaults of
``ThemeProgress`` are part of what is stored: changing one would change every stored notebook."""

import dataclasses
import enum
import types
import typing
from collections.abc import Mapping
from typing import Any, TypeVar

from coach.engine.notebook import ExerciseRequest, Notebook
from coach.engine.placement import Placement

CODEC_VERSION = 1

_T = TypeVar("_T")


class CodecError(ValueError):
    """A stored value that does not load: an unknown or missing version, or a malformed field."""


def notebook_to_json(nb: Notebook) -> dict[str, Any]:
    data = _dump(nb)
    data["progress"] = {theme_id: _lean(progress) for theme_id, progress in nb.progress.items()}
    return data


def notebook_from_json(data: Mapping[str, Any]) -> Notebook:
    return _load(Notebook, data)


def request_to_json(req: ExerciseRequest) -> dict[str, Any]:
    return _dump(req)


def request_from_json(data: Mapping[str, Any]) -> ExerciseRequest:
    return _load(ExerciseRequest, data)


def placement_to_json(pl: Placement) -> dict[str, Any]:
    return _dump(pl)


def placement_from_json(data: Mapping[str, Any]) -> Placement:
    return _load(Placement, data)


def _dump(document: Any) -> dict[str, Any]:
    return {"v": CODEC_VERSION, **_encode(document)}


def _load(cls: type[_T], data: Mapping[str, Any]) -> _T:
    if "v" not in data:
        raise CodecError("no codec version")
    if type(data["v"]) is not int or data["v"] != CODEC_VERSION:
        raise CodecError(f"unknown codec version {data['v']!r}")
    return typing.cast(_T, _decode_dataclass(cls, {key: value for key, value in data.items() if key != "v"}, ""))


def _encode(value: Any) -> Any:
    """``value`` as JSON-native data: a dataclass as an object with every field, defaults included; an enum as its
    value; a tuple as a list; a frozenset as a sorted list; a mapping as an object."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _encode(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return value.value
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, tuple):
        return [_encode(item) for item in value]
    if isinstance(value, frozenset):
        return sorted(_encode(item) for item in value)
    if isinstance(value, Mapping) and all(type(key) is str for key in value):
        return {key: _encode(item) for key, item in value.items()}
    raise TypeError(f"the codec cannot store a {type(value).__name__}")


def _lean(value: Any) -> dict[str, Any]:
    """The dataclass ``value`` as ``_encode`` gives it, without the fields that hold their default; loading gives each
    its default back. A value of another type than the default is kept (False is not 0)."""
    return {
        f.name: _encode(getattr(value, f.name))
        for f in dataclasses.fields(value)
        if f.default is dataclasses.MISSING
        or type(getattr(value, f.name)) is not type(f.default)
        or getattr(value, f.name) != f.default
    }


def _decode(hint: Any, data: Any, path: str) -> Any:
    """``data`` loaded as a value of the annotated type ``hint``; ``path`` names it in a ``CodecError``."""
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if dataclasses.is_dataclass(hint) and isinstance(hint, type):
        return _decode_dataclass(hint, data, path)
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        raw = _expect(int if issubclass(hint, int) else str, data, path)
        try:
            return hint(raw)
        except ValueError:
            raise CodecError(f"{path}: {raw!r} is not a {hint.__name__}") from None
    if hint is float and type(data) is int:
        return float(data)
    if hint in (int, float, str, bool):
        return _expect(hint, data, path)
    if origin is types.UnionType and len(args) == 2 and types.NoneType in args:
        (inner,) = (arg for arg in args if arg is not types.NoneType)
        return None if data is None else _decode(inner, data, path)
    if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
        return tuple(_decode(args[0], item, f"{path}[{i}]") for i, item in enumerate(_expect(list, data, path)))
    if origin is frozenset:
        return frozenset(_decode(args[0], item, f"{path}[{i}]") for i, item in enumerate(_expect(list, data, path)))
    if origin is Mapping:
        return {
            _decode(args[0], key, path): _decode(args[1], item, _at(path, key))
            for key, item in _expect(dict, data, path).items()
        }
    raise TypeError(f"{path}: the codec cannot load a {hint}")


def _decode_dataclass(cls: Any, data: Any, path: str) -> Any:
    """An instance of the dataclass ``cls`` from an object holding its fields; a field the object lacks takes its
    default."""
    fields = {f.name: f for f in dataclasses.fields(cls)}
    unknown = sorted(set(_expect(dict, data, path)) - set(fields))
    if unknown:
        raise CodecError(f"{_at(path, unknown[0])}: unknown field")
    hints = typing.get_type_hints(cls)
    kwargs = {}
    for name, f in fields.items():
        if name in data:
            kwargs[name] = _decode(hints[name], data[name], _at(path, name))
        elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
            raise CodecError(f"{_at(path, name)}: missing")
    return cls(**kwargs)


def _expect(kind: type, data: Any, path: str) -> Any:
    """``data`` if its JSON type is exactly ``kind`` (a bool is not an int)."""
    if type(data) is not kind:
        raise CodecError(f"{path}: expected {kind.__name__}, got {type(data).__name__}")
    return data


def _at(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key
