"""조건의 정책 덮어쓰기를 배포 정책에 적용합니다.

**정책 모델은 모르는 키를 조용히 버립니다.** `extra="forbid"` 가 아니라서 `effortt: low` 처럼
오타를 낸 덮어쓰기도 검증을 통과하고, 기준선과 같은 정책으로 돕니다. 결과는 나오는데 조건이
안 바뀌어서 "차이 없음" 으로 읽힙니다. 그래서 경로가 실제로 있는지를 여기서 먼저 봅니다.

**객체를 통째로 덮어쓰지 않습니다.** 경로의 끝 키만 확인하므로, 객체 값 안의 오타 키는 같은
이유로 조용히 사라집니다. 안의 값마다 경로를 적습니다.

값은 원래 모델 클래스로 다시 검증합니다. `effort` 의 enum 이나 `model` 의 slug 검사 같은
제품 검증을 그대로 씁니다.
"""

from collections.abc import Collection, Mapping
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from benchmarks.experiment.definition import Condition
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = [
    "OverrideError",
    "known_prompt_names",
    "apply_overrides",
    "prompt_file_problems",
    "prompt_override_key",
    "with_prompt_files",
]

_ITEM_KEYS = ("key", "name")
"""목록 항목을 가리키는 이름으로 보는 필드입니다. 모델 목록을 가진 정책은 항목을 이 이름으로 가립니다."""


def known_prompt_names() -> frozenset[str]:
    """주입할 수 있는 지시문 이름입니다. 정본인 한국어 묶음의 이름이고, 다른 언어는 아직 없는 이름도 주입으로 채웁니다."""
    return frozenset(load_policies().prompt_fallbacks)


class OverrideError(ValueError):
    """덮어쓰기를 적용할 수 없습니다. 경로와 이유를 담습니다."""


def apply_overrides(policies: Policies, overrides: Mapping[str, object]) -> Policies:
    """덮어쓰기를 적용한 정책을 돌려줍니다. 비었으면 받은 정책 그대로입니다.

    Raises:
        OverrideError: 경로가 정책에 없거나, 덮어쓴 값이 정책 검증을 못 넘었습니다.
    """
    for path, value in overrides.items():
        policies = _apply_one(policies, path, value)
    return policies


def prompt_override_key(name: str) -> str:
    """프롬프트 하나를 인라인으로 덮어쓰는 경로입니다."""
    return f"prompt_fallbacks.{name}"


def with_prompt_files(condition: Condition, folder: Path) -> dict[str, object]:
    """조건의 덮어쓰기에 프롬프트 파일 내용을 인라인 덮어쓰기로 더합니다.

    파일도 조건이 선언한 차이라, 인라인과 같은 길로 주입해야 배포와의 대응 판정이 선언된 차이로 셉니다.
    `prompt_file_problems` 가 빈 조건에만 부릅니다.

    Args:
        folder: 실험 정의 파일이 있는 폴더입니다. 조건의 파일 경로는 여기서 풉니다.
    """
    files = {
        prompt_override_key(name): (folder / relative).read_text(encoding="utf-8")
        for name, relative in condition.prompts.items()
    }
    return {**condition.overrides, **files}


def prompt_file_problems(
    condition: Condition, folder: Path, known: Collection[str]
) -> tuple[str, ...]:
    """조건이 적은 프롬프트 파일에서 걸리는 것 전부입니다. 비었으면 읽어 주입할 수 있습니다.

    Args:
        folder: 실험 정의 파일이 있는 폴더입니다. 이 밖의 파일은 정의와 함께 남지 않아 받지 않습니다.
        known: 기준 정책에 있는 프롬프트 이름입니다.
    """
    found = (
        _prompt_file_problem(condition, folder, known, name, relative)
        for name, relative in sorted(condition.prompts.items())
    )
    return tuple(problem for problem in found if problem)


def _prompt_file_problem(
    condition: Condition, folder: Path, known: Collection[str], name: str, relative: str
) -> str | None:
    where = f"{condition.name}: prompts.{name}"
    if name not in known:
        return f"{where}: 모르는 프롬프트 이름입니다"
    if prompt_override_key(name) in condition.overrides:
        return f"{where}: 파일과 인라인 덮어쓰기({prompt_override_key(name)})를 둘 다 줬습니다"
    path = (folder / relative).resolve()
    if not path.is_relative_to(folder.resolve()):
        return f"{where}: 정의 폴더 밖의 파일입니다({relative}). 정의 옆에 둡니다"
    if not path.is_file():
        return f"{where}: 프롬프트 파일이 없습니다({relative})"
    if not path.read_text(encoding="utf-8").strip():
        return f"{where}: 프롬프트 파일이 비었습니다({relative})"
    return None


def _apply_one(policies: Policies, path: str, value: object) -> Policies:
    head, _, rest = path.partition(".")
    if head not in {field.name for field in fields(policies)}:
        raise OverrideError(f"{path}: 정책에 `{head}` 가 없습니다")
    if not rest:
        raise OverrideError(f"{path}: 정책 하나를 통째로 바꾸지 않습니다. 안쪽 값을 적습니다")
    current = getattr(policies, head)
    updated = (
        _override_model(current, rest, value, path)
        if isinstance(current, BaseModel)
        else _override_mapping(current, rest, value, path)
    )
    changes: dict[str, Any] = {head: updated}
    return replace(policies, **changes)


def _override_model(model: BaseModel, rest: str, value: object, path: str) -> BaseModel:
    if _has_mapping(value):
        raise OverrideError(f"{path}: 객체를 통째로 덮어쓰지 않습니다. 안의 값마다 경로를 적습니다")
    tree = model.model_dump(mode="python")
    *walk, leaf = rest.split(".")
    node: Any = tree
    for part in walk:
        node = _child(node, part, path)
    if not isinstance(node, dict) or leaf not in node:
        raise OverrideError(f"{path}: `{leaf}` 가 정책에 없습니다")
    node[leaf] = value
    try:
        return type(model).model_validate(tree)
    except ValidationError as error:
        reason = error.errors()[0]["msg"]
        raise OverrideError(f"{path}: 정책 검증을 못 넘었습니다 — {reason}") from error


def _has_mapping(value: object) -> bool:
    if isinstance(value, Mapping):
        return True
    return isinstance(value, list | tuple) and any(_has_mapping(item) for item in value)


def _override_mapping(
    mapping: Mapping[str, str], key: str, value: object, path: str
) -> Mapping[str, str]:
    """프롬프트처럼 이름을 키로 갖는 사전입니다. 키에 점이 안 들어가 한 조각으로 봅니다.

    지시문은 그 언어 묶음에 아직 없어도 한국어 묶음에 있는 이름이면 주입으로 더합니다(번역 기준선).
    """
    if key not in mapping and not (
        path.startswith("prompt_fallbacks.") and key in known_prompt_names()
    ):
        raise OverrideError(f"{path}: `{key}` 가 정책에 없습니다")
    if not isinstance(value, str):
        raise OverrideError(f"{path}: 문자열이어야 합니다")
    return {**mapping, key: value}


def _child(node: Any, part: str, path: str) -> Any:
    if isinstance(node, dict):
        if part not in node:
            raise OverrideError(f"{path}: `{part}` 가 정책에 없습니다")
        return node[part]
    if isinstance(node, list | tuple):
        for item in node:
            if isinstance(item, dict) and any(item.get(name) == part for name in _ITEM_KEYS):
                return item
        raise OverrideError(f"{path}: 목록에 `{part}` 라는 항목이 없습니다")
    raise OverrideError(f"{path}: `{part}` 앞이 더 들어갈 수 없는 값입니다")
