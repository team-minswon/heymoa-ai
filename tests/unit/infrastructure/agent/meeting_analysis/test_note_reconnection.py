import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from heymoa.application.interfaces.deletion.note_reconnection import ReconnectorUnavailableError
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.infrastructure.agent.analysis.note_reconnection import LangChainNoteReconnector
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.schemas.note.reconnections import ReconnectionInputBody

FIXTURES = Path(__file__).parents[4] / "fixtures" / "note_reconnection"


def _build(answer: object, **updates: Any) -> tuple[LangChainNoteReconnector, Mock, list[Any]]:
    calls: list[Any] = []

    async def invoke(messages: Any, config: Any) -> object:
        calls.append((messages, config))
        if isinstance(answer, Exception):
            raise answer
        return answer

    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value.with_structured_output.return_value = RunnableLambda(invoke)
    policies = load_policies()
    generator = LangChainNoteReconnector(
        policies.meeting_analysis.model_copy(update=updates),
        registry,
        StaticPrompts(policies.prompt_fallbacks),
    )
    return generator, registry, calls


def _input() -> ReconnectionInputBody:
    return ReconnectionInputBody.model_validate_json((FIXTURES / "input.json").read_text())


async def test_전용_프롬프트와_스키마로_확정_id를_그대로_전달합니다() -> None:
    result = json.loads((FIXTURES / "result.json").read_text())
    model, registry, calls = _build(
        {"raw": AIMessage(content=""), "parsed": result, "parsing_error": None}
    )
    answer = await model.reconnect(_input().to_input())
    assert answer.groups[0].meeting_links[0].kind == "SUPERSEDES"
    assert json.loads(calls[0][0][-1].content) == json.loads(_input().model_dump_json())
    assert calls[0][1]["metadata"]["prompt"] == "meeting/deletion-reconnection"
    assert registry.chat_model.call_args.kwargs == {"max_retries": 0}


@pytest.mark.parametrize(
    "answer",
    [
        {"raw": AIMessage(content=""), "parsed": None, "parsing_error": None},
        {"parsed": {}, "parsing_error": ValueError("응답 불완전")},
        {
            "raw": AIMessage(
                content="", response_metadata={"model_provider": "openai", "status": "incomplete"}
            ),
            "parsed": {},
            "parsing_error": None,
        },
    ],
)
async def test_불완전_출력은_빈_성공이_되지_않습니다(answer: object) -> None:
    model, _, calls = _build(answer)
    with pytest.raises(ValueError):
        await model.reconnect(_input().to_input())
    assert len(calls) == 1


async def test_범위를_잘라서_빠뜨리지_않고_입력_예산_초과를_거절합니다() -> None:
    model, registry, calls = _build(None, max_input_characters=1)
    with pytest.raises(MeetingInputTooLargeError):
        await model.reconnect(_input().to_input())
    assert calls == []
    registry.chat_model.assert_not_called()


async def test_모델_실패에_숨은_재시도가_없습니다() -> None:
    model, _, calls = _build(TimeoutError())
    with pytest.raises(ReconnectorUnavailableError):
        await model.reconnect(_input().to_input())
    assert len(calls) == 1


async def test_모델_대기는_기한에_끝납니다() -> None:
    policies = load_policies()
    spec = policies.meeting_analysis.deletion_reconnection.model_copy(
        update={"timeout_seconds": 0.01}
    )
    model, registry, _ = _build(None, deletion_reconnection=spec)

    async def wait(messages: Any) -> None:
        await asyncio.Event().wait()

    registry.chat_model.return_value.with_structured_output.return_value = RunnableLambda(wait)
    with pytest.raises(ReconnectorUnavailableError):
        await model.reconnect(_input().to_input())
