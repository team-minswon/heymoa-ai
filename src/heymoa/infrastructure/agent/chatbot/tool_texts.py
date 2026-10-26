"""모델에 묶는 도구의 설명을 그 언어의 문구로 바꿔 끼웁니다.

한국어 설명은 도구 선언 옆에 그대로 두고, 다른 언어는 `policies/phrases/<언어>.yml` 의 `chat/tool/…` 키로
갈아 끼웁니다. 모델이 읽는 것은 묶인 스키마뿐이라 여기서만 바꾸면 실행·인자 검증은 언어와 상관없이 같습니다.

키는 도구 설명이 `chat/tool/<이름>`, 스키마 안 설명이 `chat/tool/<이름>/parameters.properties.<칸>…` 처럼 스키마
경로입니다. 그 언어에 `chat/tool/` 키가 하나도 없으면(한국어) 도구를 그대로 넘깁니다.
"""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

__all__ = ["PREFIX", "Bindable", "bindable", "tool_texts"]

PREFIX = "chat/tool/"

type Bindable = BaseTool | dict[str, Any]


def bindable(tools: Sequence[Bindable], phrases: Mapping[str, str]) -> list[Bindable]:
    """`bind_tools` 에 넘길 도구입니다.

    Raises:
        KeyError: 바꿔 끼우는 언어인데 이 도구의 문구가 빠졌습니다. 두 언어가 섞인 스키마를 묶지 않습니다.
    """
    if not any(name.startswith(PREFIX) for name in phrases):
        return list(tools)
    return [_localized(convert_to_openai_tool(tool), phrases) for tool in tools]


def tool_texts(tools: Sequence[Bindable]) -> dict[str, str]:
    """도구들의 문구 키와 지금(한국어) 본문입니다. 번역 대상 목록이자 preflight 가 대조하는 이름입니다."""
    return {
        key: text
        for tool in tools
        for key, text in _descriptions(convert_to_openai_tool(tool)["function"])
    }


def _localized(tool: dict[str, Any], phrases: Mapping[str, str]) -> dict[str, Any]:
    function = tool["function"]
    return tool | {"function": _replaced(function, (), function["name"], phrases)}


def _replaced(value: Any, path: tuple[str, ...], name: str, phrases: Mapping[str, str]) -> Any:
    if isinstance(value, list):
        return [_replaced(each, (*path, str(n)), name, phrases) for n, each in enumerate(value)]
    if not isinstance(value, dict):
        return value
    copied = {key: _replaced(each, (*path, key), name, phrases) for key, each in value.items()}
    if isinstance(value.get("description"), str):
        copied["description"] = phrases[_key(name, path)]
    return copied


def _descriptions(function: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    yield from _walk(function, (), function["name"])


def _walk(value: Any, path: tuple[str, ...], name: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, list):
        for n, each in enumerate(value):
            yield from _walk(each, (*path, str(n)), name)
        return
    if not isinstance(value, dict):
        return
    if isinstance(value.get("description"), str):
        yield _key(name, path), value["description"]
    for key, each in value.items():
        yield from _walk(each, (*path, key), name)


def _key(name: str, path: tuple[str, ...]) -> str:
    return f"{PREFIX}{name}" + (f"/{'.'.join(path)}" if path else "")
