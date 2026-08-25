import json
from typing import Any, cast

from tests.evaluation.live_context.private_contract import PrivateEvalError


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def keys(value: dict[str, Any], expected: set[str], name: str) -> None:
    expect(value.keys() == expected, f"{name} schema mismatch")


def object_(value: dict[str, Any], key: str) -> dict[str, Any]:
    return dict_(value.get(key), key)


def dict_(value: object, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PrivateEvalError(f"{name} must be an object")
    return value


def list_(value: dict[str, Any], key: str) -> list[Any]:
    item = value.get(key)
    if not isinstance(item, list):
        raise PrivateEvalError(f"{key} must be a list")
    return item


def string(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise PrivateEvalError(f"{key} must be a non-empty string")
    return item


def strings(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise PrivateEvalError(f"{name} must be a string list")
    return value


def string_list(value: dict[str, Any], key: str) -> list[str]:
    return strings(list_(value, key), key)


def integer(value: dict[str, Any], key: str) -> int:
    item = value.get(key)
    if not is_integer(item):
        raise PrivateEvalError(f"{key} must be an integer")
    return cast(int, item)


def integer_list(value: dict[str, Any], key: str) -> list[int]:
    items = list_(value, key)
    expect(all(is_integer(item) and item >= 1 for item in items), f"{key} mismatch")
    return items


def optional_string(value: dict[str, Any], key: str) -> str | None:
    item = value.get(key)
    expect(item is None or isinstance(item, str) and bool(item), f"{key} mismatch")
    return item


def optional_integer(value: dict[str, Any], key: str) -> int | None:
    item = value.get(key)
    expect(item is None or is_integer(item), f"{key} mismatch")
    return item


def sha(value: dict[str, Any], key: str) -> str:
    item = string(value, key)
    expect(
        len(item) == 64 and all(char in "0123456789abcdef" for char in item),
        f"{key} must be lowercase SHA-256",
    )
    return item


def is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
