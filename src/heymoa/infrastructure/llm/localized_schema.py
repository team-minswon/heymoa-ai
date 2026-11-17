"""영어 출력 스키마의 라벨을 한국어 정본 값과 연결합니다."""

import re
from collections.abc import Mapping
from functools import partial
from typing import Any

__all__ = ["localize_schema", "restore_labels"]


def localize_schema(
    name: str, schema: dict[str, Any], phrases: Mapping[str, str]
) -> dict[str, Any]:
    """스키마의 설명·enum·const 만 번역합니다. 필드 이름은 그대로 둡니다."""
    localized: dict[str, Any] = _localized(schema, f"code/meeting/schema/{name}", phrases)
    return localized


def _localized(value: Any, path: str, phrases: Mapping[str, str]) -> Any:
    if isinstance(value, list):
        return [_localized(each, f"{path}/{n}", phrases) for n, each in enumerate(value)]
    if not isinstance(value, dict):
        return value
    copied = {}
    for key, each in value.items():
        here = f"{path}/{key}"
        if key == "enum":
            copied[key] = [_phrase(item, f"{here}/{item}", phrases) for item in each]
            if len(set(copied[key])) != len(each):
                raise ValueError(f"출력 라벨 번역이 겹칩니다: {here}")
        elif key in {"description", "const"}:
            copied[key] = _phrase(each, f"{here}/{each}" if key == "const" else here, phrases)
        else:
            copied[key] = _localized(each, here, phrases)
    return copied


def _phrase(value: Any, key: str, phrases: Mapping[str, str]) -> Any:
    return phrases[key] if isinstance(value, str) and re.search("[가-힣]", value) else value


def restore_labels(value: Any, schema: dict[str, Any], localized: dict[str, Any]) -> Any:
    """스키마가 정한 라벨 필드만 한국어 정본 값으로 되돌립니다. 본문·근거 문자열은 바꾸지 않습니다."""
    return _restored(value, schema, localized, schema, localized)


def _restored(
    value: Any,
    source: dict[str, Any],
    target: dict[str, Any],
    source_root: dict[str, Any],
    target_root: dict[str, Any],
) -> Any:
    restore = partial(_restored, source_root=source_root, target_root=target_root)
    if "$ref" in source:
        return restore(
            value, _resolve(source_root, source["$ref"]), _resolve(target_root, target["$ref"])
        )
    if "enum" in source:
        return _label(value, source["enum"], target["enum"])
    if "const" in source:
        return _label(value, [source["const"]], [target["const"]])
    if "anyOf" in source:
        index = next(
            (
                n
                for n, branch in enumerate(source["anyOf"])
                if (branch.get("type") == "null") == (value is None)
            ),
            0,
        )
        return restore(value, source["anyOf"][index], target["anyOf"][index])
    if isinstance(value, list) and "items" in source:
        return [restore(item, source["items"], target["items"]) for item in value]
    if isinstance(value, dict) and "properties" in source:
        return {
            key: restore(item, source["properties"][key], target["properties"][key])
            if key in source["properties"]
            else item
            for key, item in value.items()
        }
    return value


def _resolve(root: dict[str, Any], reference: str) -> dict[str, Any]:
    node = root
    for part in reference.removeprefix("#/").split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def _label(value: Any, source: list[Any], target: list[Any]) -> Any:
    if source == target:
        return value
    if value not in target:
        raise ValueError("영어 출력에 정의되지 않은 라벨이 있습니다")
    return source[target.index(value)]
