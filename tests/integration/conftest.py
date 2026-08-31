"""통합 테스트 전용 설정. 공용 fixture는 tests/conftest.py에 있습니다.

**가짜 모델과 대역이 여기 있는 이유**는 두 테스트 파일이 같이 쓰기 때문입니다.
테스트 파일끼리 import하면 mypy가 모듈을 못 찾습니다 (`__init__.py`가 없습니다).
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import create_engine, text

from heymoa.application.policies.runtime import StreamingPolicy
from tests.doubles.assembly import FakeEmbeddings, test_app
from tests.factories.policies import STREAMING

OUR_NOTE = "0NOTE00000001"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"


def chat_app(
    database_url: str,
    model: BaseChatModel,
    *,
    server: httpx.AsyncBaseTransport | None = None,
    callback: httpx.AsyncBaseTransport | None = None,
    external: httpx.AsyncBaseTransport | None = None,
    embeddings: Any = None,
    analyzer: Any = None,
    keepalive_seconds: float | None = None,
) -> FastAPI:
    """대역을 끼운 앱입니다. 배선은 `tests/doubles/assembly.py`가 갖습니다.

    **프로덕션 `container`에 갈아끼우기 인자를 두지 않으려고** 조립을 대역 쪽에 뒀고,
    둘이 갈라지지 않는지는 손으로 맞춥니다. 대조하던 검사는 v005에서 걷었습니다.
    """
    app: FastAPI = test_app(
        database_url,
        model=model,
        embeddings=embeddings if embeddings is not None else FakeEmbeddings(),
        server=server,
        callback=callback,
        external=external,
        analyzer=analyzer,
        streaming=_streaming(keepalive_seconds),
    )
    return app


class ScriptedChatModel(BaseChatModel):
    """대본대로 답합니다.

    도구 호출은 `tool_call_chunks`로 흘리고, 텍스트는 세 글자씩 쪼갭니다.
    `GenericFakeChatModel`이 스트리밍에서 `tool_calls`를 잃어서 직접 만듭니다.
    """

    replies: list[AIMessage] = []
    calls: int = 0
    prompts: list[list[BaseMessage]] = []

    bound: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        """무엇이 바인딩됐는지만 적어둡니다. 무엇을 부를지는 대본이 정합니다."""
        self.bound.extend(getattr(t, "name", str(t)) for t in tools)
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("스트리밍만 씁니다")

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self.prompts.append(list(messages))
        # 대본이 떨어지면 마지막 답을 반복합니다. 턴이 늘어날 때마다 대본을 늘리지
        # 않아도 되고, 도구 호출을 반복하지 않아서 루프가 안 생깁니다.
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        object.__setattr__(self, "calls", self.calls + 1)
        if reply.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content=reply.content,
                    tool_call_chunks=[
                        {
                            "name": call["name"],
                            "args": json.dumps(call["args"]),
                            "id": call["id"],
                            "index": 0,
                        }
                        for call in reply.tool_calls
                    ],
                )
            )
            return
        body = str(reply.content)
        for i in range(0, len(body), 3):
            yield ChatGenerationChunk(message=AIMessageChunk(content=body[i : i + 3]))


class TimedChatModel(BaseChatModel):
    """시나리오대로 **시간을 두고** 흘립니다 (APP-203).

    `ScriptedChatModel`은 무엇을 뱉을지는 정하지만 언제 뱉을지는 안 정합니다. 그래서
    토큰이 전부 마지막에 몰려 나와도 기존 테스트는 통과합니다 — 실시간성이 깨진 것을
    잡아낼 시간 축이 없습니다.

    `script`는 `(지연초, 텍스트)` 목록입니다. 각 청크 **앞에** 그만큼 쉽니다. 첫 항목의
    지연이 곧 "모델이 답하기까지 조용한 구간"이라 keepalive 검증에 씁니다.

    `_astream`을 직접 구현합니다. 동기 `_stream`만 두면 LangChain이 그것을 스레드로
    돌려서 `time.sleep`이 이벤트 루프 밖에서 자고, 우리가 재려는 것이 스트리밍 지연인지
    스레드 전환인지 흐려집니다.
    """

    script: list[tuple[float, str]] = []
    fail_with: str = ""
    """비어 있지 않으면 청크를 다 흘린 뒤 이 메시지로 터집니다. 무종료 경로 검증용입니다."""

    @property
    def _llm_type(self) -> str:
        return "timed"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "TimedChatModel":
        """**도구를 무시하고 자기를 그대로 돌려줍니다.**

        범위가 붙은 턴은 전사 검색을 바인딩합니다(예전 `note` 프로필은 안 붙였습니다).
        부모 구현이 `NotImplementedError`라 이게 없으면 이 파일의 판정이 시간 축에
        닿기도 전에 죽습니다 — 여기서 재는 것은 도구가 아니라 **프레임이 도착하는 시각**입니다.
        """
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("스트리밍만 씁니다")

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        for delay, chunk in self.script:
            await asyncio.sleep(delay)
            yield ChatGenerationChunk(message=AIMessageChunk(content=chunk))
        if self.fail_with:
            raise RuntimeError(self.fail_with)


@pytest.fixture
def timed_model() -> Callable[..., BaseChatModel]:
    """`TimedChatModel`을 fixture로 건넵니다. **테스트 파일이 conftest를 import하면 안 됩니다** —
    `__init__.py`가 없어서 mypy가 같은 파일을 `conftest`와 `tests.integration.conftest`
    두 모듈로 보고 검사를 통째로 멈춥니다. 가짜들이 여기 모여 있는 이유가 그것입니다.
    """

    def build(script: list[tuple[float, str]], fail_with: str = "") -> BaseChatModel:
        return TimedChatModel(script=script, fail_with=fail_with)

    return build


@pytest.fixture
def checkpoint_db(schema: str) -> str:
    """지난 실행이 남긴 checkpoint를 지웁니다.

    `TEST_DATABASE_URL`로 같은 DB를 재사용하면 여기가 없을 때 **두 번째 실행부터** 깨집니다 —
    1턴이라고 믿은 자리에 이전 실행의 턴이 이미 쌓여 있습니다.
    """
    engine = create_engine(schema)
    with engine.begin() as conn:
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS checkpoint_migrations CASCADE"))
    engine.dispose()
    return schema


def notes_body(note_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "success": True,
        "data": {
            "notes": [
                {
                    "noteId": n,
                    "title": f"회의 {n[-1]}",
                    "meetingStatus": "ENDED",
                    "createdAt": "2026-07-22T00:00:00Z",
                    "hasAnalysis": True,
                }
                for n in note_ids
            ]
        },
        "error": None,
    }


class _Server:
    """heymoa-server 내부 조회 API 대역입니다.

    **우리 워크스페이스에는 `OUR_NOTE`만 있습니다.** 다른 노트는 DB에 있어도
    목록에 없어서 검색·읽기 필터에서 빠져야 합니다.
    """

    def __init__(self, note_ids: Sequence[str] = (OUR_NOTE,)) -> None:
        self.note_ids = list(note_ids)
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if "/workspaces/" in request.url.path:
            return httpx.Response(200, json=notes_body(self.note_ids))
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": OUR_NOTE,
                    "title": "스프린트 회의",
                    "meetingStatus": "ENDED",
                    "transcript": [{"text": OUR_TEXT, "startMs": 120000}],
                    "analysis": None,
                },
                "error": None,
            },
        )


def _streaming(keepalive_seconds: float | None) -> StreamingPolicy:
    """간격을 안 주면 배포와 같습니다. 15초를 실제로 기다리는 시험만 줄여 씁니다."""
    if keepalive_seconds is None:
        return STREAMING
    return StreamingPolicy(keepalive_interval_seconds=keepalive_seconds)
