"""세션의 실패 종류와 화면의 영어 안내를 함께 검증합니다."""

from collections.abc import AsyncGenerator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from langgraph.errors import GraphRecursionError

from heymoa.application.dto.turn_events import TurnFailed
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.chatbot.session import GraphSession
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools import default_catalog
from heymoa.presentation.schemas.events import ErrorEvent
from tests.factories.chat import context

ENGLISH = load_policies(language=Language.EN)


class Graph:
    def __init__(self, error: Exception | None) -> None:
        self.error = error

    async def astream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any]:
        if self.error is not None:
            raise self.error
        if False:
            yield None

    async def aget_state(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(interrupts=[], values={}, tasks=[])


@pytest.mark.parametrize(
    "error,code,message",
    [
        (
            GraphRecursionError("한도"),
            "INTERNAL",
            "This conversation is too long to finish this turn. Please narrow your question and try again.",
        ),
        (RuntimeError("내부 오류"), "INTERNAL", "A temporary error occurred."),
        (
            ContextUnavailableError("맥락을 읽지 못했습니다"),
            "CONTEXT_UNAVAILABLE",
            "Could not load the information needed to answer. Please try again.",
        ),
        (None, "INTERNAL", "Could not generate an answer."),
    ],
)
async def test_영어_실패_안내가_코드를_바꾸지_않습니다(
    error: Exception | None, code: str, message: str
) -> None:
    ctx = context()
    ctx = replace(ctx, turn=replace(ctx.turn, language=Language.EN))
    events = GraphEvents(
        default_catalog(ENGLISH.chat.limits.rendering, phrases=ENGLISH.phrases),
        lambda _: False,
        ctx.references,
        answers=frozenset(),
        hold_chars=100,
    )
    session = GraphSession(cast(Any, Graph(error)), ctx, events, 10, phrases=ENGLISH.phrases)
    found = [event async for event in session.stream()]
    failure = ErrorEvent.of(cast(TurnFailed, found[-1]))
    assert (failure.code, failure.message) == (code, message)
