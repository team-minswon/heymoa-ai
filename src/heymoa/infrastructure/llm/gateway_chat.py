"""게이트웨이 채팅 모델입니다. 호출이 취소되면 그 사실을 콜백에 알리고, 답 없이 끝난 스트림을 실패로 올립니다.

LangChain 의 `agenerate` 는 호출을 `gather` 로 감싸고 그 결과를 돌며 오류 콜백을 부르는데, 바깥 작업이 취소되면
`gather` 가 먼저 취소를 올려 그 순회가 돌지 않습니다. 그래서 취소된 호출에는 끝 콜백도 오류 콜백도 오지 않습니다.
취소는 `gather` 가 이 자리에 전달하므로 여기서 오류 콜백을 부릅니다. 이미 콜백을 받은 경로가 한 번 더 부르는
것은 기록기가 걸러냅니다.

**끝 사건은 SDK 스트림에서 봅니다.** LangChain 은 `response.failed` 를 청크로 옮기지 않아서, 게이트웨이가
provider 차단으로 스트림을 끝내면 「No generations found in stream.」 만 남고 끝난 이유가 사라집니다(APP-1482).
"""

import asyncio
import re
from collections.abc import AsyncIterator, Mapping
from typing import Any, Self

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult, LLMResult
from langchain_openai import ChatOpenAI
from pydantic import model_validator

from heymoa.infrastructure.llm.failures import BLOCKED_FINISH_REASONS, GatewayStreamStoppedError

__all__ = ["GatewayChatOpenAI"]


class GatewayChatOpenAI(ChatOpenAI):
    @model_validator(mode="after")
    def _watch_stream_ends(self) -> Self:
        if self.root_async_client is not None and not isinstance(
            self.root_async_client, _EndWatchingClient
        ):
            self.root_async_client = _EndWatchingClient(self.root_async_client)
        return self

    async def _agenerate_with_cache(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        try:
            return await super()._agenerate_with_cache(messages, stop, run_manager, **kwargs)
        except asyncio.CancelledError as error:
            if run_manager is not None:
                await run_manager.on_llm_error(error, response=LLMResult(generations=[]))
            raise


class _EndWatchingClient:
    """비동기 클라이언트에서 `responses.create` 스트림만 감쌉니다. 나머지는 원래 클라이언트입니다."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.responses = _EndWatchingResponses(client.responses)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class _EndWatchingResponses:
    def __init__(self, responses: Any) -> None:
        self._responses = responses

    def __getattr__(self, name: str) -> Any:
        return getattr(self._responses, name)

    async def create(self, **kwargs: Any) -> Any:
        created = await self._responses.create(**kwargs)
        return _EndWatchingStream(created) if kwargs.get("stream") else created


class _EndWatchingStream:
    """사건을 그대로 흘리다가, 답 없이 끝난 끝 사건에서 `GatewayStreamStoppedError` 를 올립니다."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    async def __aenter__(self) -> Self:
        await self._stream.__aenter__()
        return self

    async def __aexit__(self, *exc_info: Any) -> Any:
        return await self._stream.__aexit__(*exc_info)

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._events()

    async def _events(self) -> AsyncIterator[Any]:
        async for event in self._stream:
            stopped = to_stream_stopped(event)
            if stopped is not None:
                raise stopped
            yield event


def to_stream_stopped(event: Any) -> GatewayStreamStoppedError | None:
    """끝 사건이 답 없이 끝났으면 그 신호를, 아니면 `None` 을 돌려줍니다.

    `response.failed` 는 늘 실패입니다. `response.incomplete` 는 막혀서 끝났을 때만 실패이고,
    길이 상한(`max_output_tokens`)으로 끊긴 것은 지금처럼 흘려보냅니다.
    """
    kind = getattr(event, "type", None)
    if kind not in ("response.failed", "response.incomplete"):
        return None
    response = _dump(getattr(event, "response", None))
    reasons = _finish_reasons(response)
    blocked = next((reason for reason in reasons if reason in BLOCKED_FINISH_REASONS), None)
    if kind == "response.incomplete" and blocked is None:
        return None
    error = _mapping(response.get("error"))
    return GatewayStreamStoppedError(
        finish_reason=blocked or next(iter(reasons), None),
        error_type=_word(response.get("error_type")) or _word(error.get("code")),
        provider=_word(response.get("provider"))
        or _word(_mapping(error.get("metadata")).get("provider_name")),
    )


def _finish_reasons(response: Mapping[str, Any]) -> tuple[str, ...]:
    """끝난 이유가 실리는 자리 전부입니다. 게이트웨이는 provider 원래 값(`native_finish_reason`)을 따로 둡니다."""
    found = (
        _mapping(response.get("incomplete_details")).get("reason"),
        response.get("finish_reason"),
        response.get("native_finish_reason"),
    )
    return tuple(word for word in map(_word, found) if word is not None)


_WORD = re.compile(r"[A-Za-z0-9_.\- ]{1,64}")
"""어휘로 된 값만 받습니다. 원문이 섞인 문자열은 로그로 새지 않게 버립니다."""


def _word(value: Any) -> str | None:
    return value if isinstance(value, str) and _WORD.fullmatch(value) else None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _dump(response: Any) -> Mapping[str, Any]:
    if isinstance(response, Mapping):
        return response
    dump = getattr(response, "model_dump", None)
    return _mapping(dump()) if callable(dump) else {}
