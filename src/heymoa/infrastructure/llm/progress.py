"""채팅 모델 스트림이 진행을 내는지 보고, 완료 신호 없이 끝난 응답을 답으로 넘기지 않습니다.

**진행은 사람이 볼 수 있는 조각입니다** — 답 글자, 추론 요약 글자, 도구 호출 조각.
`response.created` 처럼 내용 없는 청크는 진행이 아닙니다. 첫 진행 전에는 상한을 걸지
않습니다. 정상 턴의 첫 청크가 긴 추론 뒤에 옵니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Any, cast

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk

from heymoa.domain.exceptions import LlmIncompleteError, LlmStalledError
from heymoa.infrastructure.llm.gateway_chat import GatewayChatOpenAI

__all__ = ["PROGRESS_GAP_SECONDS", "WatchedChatOpenAI", "watch_progress"]

logger = logging.getLogger(__name__)

PROGRESS_GAP_SECONDS = 30.0
"""마지막 진행에서 다음 진행까지 기다리는 상한입니다(D-29 LLM 무진행)."""

_STALLED = "모델이 답을 이어 가지 못했습니다"
_INCOMPLETE = "모델 응답이 끝까지 오지 않았습니다"


class WatchedChatOpenAI(GatewayChatOpenAI):
    gap_seconds: float = PROGRESS_GAP_SECONDS

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        source = cast(
            AsyncGenerator[ChatGenerationChunk, None],
            super()._astream(messages, stop, run_manager, **kwargs),
        )
        async with aclosing(source), aclosing(watch_progress(source, self.gap_seconds)) as chunks:
            async for chunk in chunks:
                yield chunk


async def watch_progress(
    source: AsyncIterator[ChatGenerationChunk], gap_seconds: float
) -> AsyncGenerator[ChatGenerationChunk, None]:
    loop = asyncio.get_running_loop()
    deadline: float | None = None
    while True:
        window = asyncio.timeout_at(deadline)
        try:
            async with window:
                chunk = await anext(source)
        except StopAsyncIteration:
            logger.warning("모델 스트림이 완료 신호 없이 끝났습니다")
            raise LlmIncompleteError(_INCOMPLETE) from None
        except TimeoutError:
            if not window.expired():
                raise
            logger.warning("모델 스트림에 %.0f초 동안 진행이 없어 끊습니다", gap_seconds)
            raise LlmStalledError(_STALLED) from None
        if getattr(chunk.message, "chunk_position", None) == "last":
            status = chunk.message.response_metadata.get("status")
            if status != "completed":
                logger.warning("모델 응답이 완료되지 않았습니다: status=%s", status)
                raise LlmIncompleteError(_INCOMPLETE)
            yield chunk
            return
        if _progressed(chunk):
            deadline = loop.time() + gap_seconds
        yield chunk


def _progressed(chunk: ChatGenerationChunk) -> bool:
    message = chunk.message
    if any(
        part.get("id") or part.get("name") or part.get("args")
        for part in getattr(message, "tool_call_chunks", None) or ()
    ):
        return True
    content = message.content
    if isinstance(content, str):
        return bool(content)
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text"):
            return True
        if block.get("type") == "reasoning" and any(
            isinstance(part, dict) and part.get("text") for part in block.get("summary", [])
        ):
            return True
    return False
