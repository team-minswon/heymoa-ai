"""모델에 묶는 도구의 설명을 언어 문구로 바꿔 끼우는지입니다."""

from typing import Any

import pytest
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from heymoa.infrastructure.agent.chatbot.tool_texts import bindable, tool_texts


class _Args(BaseModel):
    query: str = Field(description="찾을 말")
    description: str = Field(default="", description="이슈 본문")


def _tool() -> StructuredTool:
    return StructuredTool.from_function(
        func=lambda query, description="": query,
        name="search_notes",
        description="회의록을 찾습니다.",
        args_schema=_Args,
    )


ENGLISH = {
    "chat/tool/search_notes": "Searches meeting notes.",
    "chat/tool/search_notes/parameters.properties.query": "What to search for",
    "chat/tool/search_notes/parameters.properties.description": "Issue body",
}


def _function(tools: list[Any]) -> dict[str, Any]:
    return dict(tools[0]["function"])


def test_도구_문구가_없는_언어는_도구를_그대로_넘긴다() -> None:
    tool = _tool()
    assert bindable([tool], {"live/precision_window": "## 앞 맥락"})[0] is tool


def test_도구_문구의_키는_도구_이름과_스키마_경로다() -> None:
    assert set(tool_texts([_tool()])) == set(ENGLISH)


def test_영어_문구는_설명만_바꾸고_이름과_인자는_그대로다() -> None:
    function = _function(bindable([_tool()], ENGLISH))
    assert (function["description"], function["parameters"]["properties"]["query"]) == (
        "Searches meeting notes.",
        {"type": "string", "description": "What to search for"},
    )


def test_설명이라는_이름의_인자도_그_설명만_바뀐다() -> None:
    function = _function(bindable([_tool()], ENGLISH))
    assert function["parameters"]["properties"]["description"]["description"] == "Issue body"


def test_원래_도구의_스키마는_건드리지_않는다() -> None:
    tool = _tool()
    bindable([tool], ENGLISH)
    assert tool.description == "회의록을 찾습니다."


def test_문구가_하나라도_빠진_언어는_묶기_전에_멈춘다() -> None:
    partial = {key: text for key, text in ENGLISH.items() if not key.endswith("query")}
    with pytest.raises(KeyError):
        bindable([_tool()], partial)
