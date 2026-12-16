"""통합 테스트 전용 설정. 공용 fixture는 tests/conftest.py에 있습니다.

**가짜 모델과 대역이 여기 있는 이유**는 두 테스트 파일이 같이 쓰기 때문입니다.
테스트 파일끼리 import하면 mypy가 모듈을 못 찾습니다 (`__init__.py`가 없습니다).
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any

import httpx
import pytest
import redis.asyncio as valkey
from fastapi import FastAPI
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.infrastructure.persistence.valkey.turn_stream import cancel_key, stream_key
from tests.doubles.assembly import FakeEmbeddings, test_app

OUR_NOTE = "0NOTE00000001"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"

TERMINAL = frozenset({"message_end", "error", "tool_approval_request"})
"""ai 가 쓰는 종료 프레임입니다. 이 뒤로 이 조각은 아무것도 안 씁니다."""


VALKEY_URL_KEY = "valkey_url"
"""`chat_app` 이 앱에 남겨 두는 자리입니다. 프로덕션 코드는 이 키를 모릅니다 — 테스트가
스트림을 되읽으려고 잡아두는 것입니다."""


def new_turn_id() -> str:
    """턴마다 스트림 키가 하나입니다. 같은 id 를 두 테스트가 쓰면 프레임이 섞입니다."""
    return new_tsid().to_string()


async def turn_frames(
    app: FastAPI, turn_id: str, *, after: str | None = None, wait_seconds: float = 20.0
) -> list[dict[str, Any]]:
    """그 턴의 스트림을 종료 프레임까지 읽습니다. server 의 리더가 하는 일과 같습니다.

    `after` 는 배타 커서입니다 — 재개 조각은 카드 뒤부터 읽어야 앞 조각의 카드를 종료로 안 봅니다.
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        frames = await written_frames(app, turn_id, after=after)
        if frames and frames[-1]["event"] in TERMINAL:
            return frames
        if time.monotonic() > deadline:
            raise AssertionError(
                f"종료 프레임이 안 왔습니다: {[frame['event'] for frame in frames]}"
            )
        await asyncio.sleep(0.02)


async def written_frames(
    app: FastAPI, turn_id: str, *, after: str | None = None
) -> list[dict[str, Any]]:
    """지금까지 쓰인 프레임입니다. 기다리지 않습니다."""
    client = valkey.Redis.from_url(getattr(app.state, VALKEY_URL_KEY), decode_responses=True)
    try:
        return _decoded(await client.xrange(stream_key(turn_id), min=f"({after}" if after else "-"))
    finally:
        await client.aclose()


async def cancel_turn(app: FastAPI, turn_id: str) -> None:
    """server 가 중지할 때 세우는 키입니다."""
    client = valkey.Redis.from_url(getattr(app.state, VALKEY_URL_KEY), decode_responses=True)
    try:
        await client.set(cancel_key(turn_id), "1", ex=600)
    finally:
        await client.aclose()


def _decoded(entries: Any) -> list[dict[str, Any]]:
    """엔트리 하나를 `{"event", "id", ...data}` 로 폅니다."""
    return [
        {"event": fields["event"], "id": entry_id, **json.loads(fields["data"])}
        for entry_id, fields in entries or []
    ]


def entry_ms(entry_id: str) -> int:
    """스트림 엔트리 id 의 앞자리가 Valkey 가 찍은 밀리초입니다."""
    return int(entry_id.split("-", 1)[0])


def chat_app(
    database_url: str,
    model: BaseChatModel,
    *,
    valkey_url: str,
    server: httpx.AsyncBaseTransport | None = None,
    external: httpx.AsyncBaseTransport | None = None,
    embeddings: Any = None,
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
        external=external,
        valkey_url=valkey_url,
    )
    setattr(app.state, VALKEY_URL_KEY, valkey_url)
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
    지연이 곧 "모델이 답하기까지 조용한 구간"입니다.

    `_astream`을 직접 구현합니다. 동기 `_stream`만 두면 LangChain이 그것을 스레드로
    돌려서 `time.sleep`이 이벤트 루프 밖에서 자고, 우리가 재려는 것이 스트리밍 지연인지
    스레드 전환인지 흐려집니다.
    """

    script: list[tuple[float, str]] = []
    fail_with: str = ""
    """비어 있지 않으면 청크를 다 흘린 뒤 이 메시지로 터집니다. 무종료 경로 검증용입니다."""

    prompts: list[list[BaseMessage]] = []
    """부를 때마다 받은 메시지입니다. 앞 턴이 이력에 어떻게 남았는지 봅니다."""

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
        self.prompts.append(list(messages))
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
        conn.execute(
            text("TRUNCATE checkpoint_writes, checkpoint_blobs, checkpoints, chat_turn_fences")
        )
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


def summary_body() -> dict[str, Any]:
    return {
        "success": True,
        "data": {"status": "NOT_AVAILABLE", "headline": None, "lead": [], "agendas": []},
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
        if request.url.path.endswith("/meeting-review/summary"):
            return httpx.Response(200, json=summary_body())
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


def chat_policies(**overrides: object) -> Any:
    """배포 정책에 실험처럼 덮어쓴 것입니다. 덮어쓰기 규칙은 실험 도구와 같은 함수를 씁니다."""
    from benchmarks.experiment.overrides import apply_overrides
    from heymoa.infrastructure.policies.loading import load_policies

    return apply_overrides(load_policies(), dict(overrides))


@pytest.fixture
def direct_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """맡기는 구조를 끈 정책으로 조립합니다. 읽기 도구가 오케스트레이터에 직결되는 경로를 보는 테스트가 씁니다.

    직결 경로는 `chat.delegation.enabled: false` 로 돌아가는 구조이고, 도구의 경계·크기 규칙은 탐색 agent
    안에서도 같은 도구가 지킵니다.
    """
    from tests.doubles import assembly

    policies = chat_policies(**{"chat.delegation.enabled": False})
    monkeypatch.setattr(assembly, "load_policies", lambda: policies)
