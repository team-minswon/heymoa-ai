"""답 없이 끝난 스트림이 끝난 이유대로 실패로 번역되는가(APP-1482).

provider 가 콘텐츠 필터로 막으면 게이트웨이는 `response.failed` 로 끝내고, LangChain 은 그 사건을
청크로 옮기지 않습니다. 막힌 것을 빈 스트림으로 읽으면 재시도가 끝없이 돕니다.
"""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest

from heymoa.infrastructure.llm.gateway.chat import _EndWatchingStream, to_stream_stopped
from heymoa.infrastructure.llm.gateway.failures import (
    FailureKind,
    GatewayStreamStoppedError,
    translate,
)


def _event(kind: str, **response: Any) -> SimpleNamespace:
    return SimpleNamespace(type=kind, response=response)


def _stopped(event: SimpleNamespace) -> GatewayStreamStoppedError:
    stopped = to_stream_stopped(event)
    assert stopped is not None
    return stopped


def test_콘텐츠_필터로_끝난_스트림은_차단이다() -> None:
    event = _event("response.failed", incomplete_details={"reason": "content_filter"})

    assert translate(_stopped(event)).kind is FailureKind.MODERATION_BLOCKED


def test_provider_원래_끝난_이유가_콘텐츠_필터여도_차단이다() -> None:
    event = _event("response.failed", finish_reason="stop", native_finish_reason="content_filter")

    assert translate(_stopped(event)).kind is FailureKind.MODERATION_BLOCKED


def test_막혀서_끊긴_incomplete_도_차단이다() -> None:
    event = _event("response.incomplete", incomplete_details={"reason": "content_filter"})

    assert translate(_stopped(event)).kind is FailureKind.MODERATION_BLOCKED


def test_차단은_그_호출_안에서_다시_부르지_않는다() -> None:
    event = _event("response.failed", finish_reason="content_filter")

    assert translate(_stopped(event)).retryable is False


def test_차단의_끝난_이유와_provider_를_남긴다() -> None:
    event = _event("response.failed", finish_reason="content_filter", provider="Azure")

    failure = translate(_stopped(event))

    assert (failure.finish_reason, failure.provider) == ("content_filter", "Azure")


def test_이유_없이_실패로_끝난_스트림은_빈_스트림처럼_다시_부른다() -> None:
    assert translate(_stopped(_event("response.failed"))).retryable is True


def test_오류_갈래가_있으면_그_갈래를_따른다() -> None:
    event = _event("response.failed", error_type="payment_required")

    assert translate(_stopped(event)).kind is FailureKind.CREDIT_EXHAUSTED


def test_길이_상한으로_끊긴_응답은_흘려보낸다() -> None:
    event = _event("response.incomplete", incomplete_details={"reason": "max_output_tokens"})

    assert to_stream_stopped(event) is None


def test_원문이_섞인_값은_남기지_않는다() -> None:
    event = _event("response.failed", finish_reason="content_filter", provider="회의 전사 원문")

    assert _stopped(event).provider is None


def test_빈_스트림은_여전히_다시_부른다() -> None:
    assert translate(ValueError("No generations found in stream.")).retryable is True


class _Source:
    def __init__(self, *events: SimpleNamespace) -> None:
        self._events = events

    async def __aiter__(self) -> AsyncIterator[SimpleNamespace]:
        for event in self._events:
            yield event


@pytest.mark.asyncio
async def test_스트림을_도는_쪽에_끝_사건에서_실패를_올린다() -> None:
    stream = _EndWatchingStream(
        _Source(
            _event("response.created"), _event("response.failed", finish_reason="content_filter")
        )
    )

    with pytest.raises(GatewayStreamStoppedError):
        async for _ in stream:
            pass
