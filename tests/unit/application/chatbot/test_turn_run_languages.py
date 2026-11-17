"""큐 이후의 바깥 실패에서도 요청별 언어를 유지하는지 확인합니다."""

import asyncio
import json
from collections.abc import AsyncGenerator

from heymoa.application.dto.turn_events import TurnEvent, TurnFailed
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.language import Language
from heymoa.presentation.schemas.events import ErrorEvent
from tests.doubles.ports import Stream


def _wire(event: TurnEvent) -> tuple[str, str]:
    assert isinstance(event, TurnFailed)
    return "error", ErrorEvent.of(event).model_dump_json()


async def _broken() -> AsyncGenerator[TurnEvent]:
    raise ContextUnavailableError("맥락을 읽지 못했습니다")
    yield  # pragma: no cover


async def test_동시_턴의_바깥_실패_언어가_섞이지_않습니다() -> None:
    stream = Stream()
    service = TurnRunService(
        stream,
        _wire,
        turn_timeout_seconds=10,
        failure_messages={Language.EN: {"CONTEXT_UNAVAILABLE": "Could not load context."}},
    )
    await service.admit(_broken(), turn_id="en", chat_id="a", language=Language.EN)
    await service.admit(_broken(), turn_id="ko", chat_id="b")
    async with asyncio.timeout(5):
        while service.running:  # noqa: ASYNC110
            await asyncio.sleep(0)
    found = {
        turn: (json.loads(data)["code"], json.loads(data)["message"])
        for turn, _, data in stream.entries
    }
    assert found == {
        "en": ("CONTEXT_UNAVAILABLE", "Could not load context."),
        "ko": ("CONTEXT_UNAVAILABLE", "맥락을 읽지 못했습니다"),
    }
