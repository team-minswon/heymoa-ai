"""통합 테스트 전용 설정. 공용 fixture는 tests/conftest.py에 있습니다.

**가짜 모델과 대역이 여기 있는 이유**는 두 테스트 파일이 같이 쓰기 때문입니다.
테스트 파일끼리 import하면 mypy가 모듈을 못 찾습니다 (`__init__.py`가 없습니다).
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import SecretStr
from sqlalchemy import create_engine, text

from heymoa_ai.analysis.adapters.embedding import OpenAIEmbedder, TranscriptEmbedder
from heymoa_ai.analysis.adapters.graph import LangGraphAnalyzer
from heymoa_ai.analysis.adapters.result_store import PgResultStore
from heymoa_ai.analysis.api.deps import AnalysisServices
from heymoa_ai.analysis.domain.ports import TranscriptAnalyzer
from heymoa_ai.chat.adapters.approval import InProcessApprovalRegistry
from heymoa_ai.chat.adapters.server.client import HttpContextClient
from heymoa_ai.chat.adapters.tools.types import ChatDeps
from heymoa_ai.chat.api.deps import ChatServices
from heymoa_ai.platform.bootstrap.di import (
    Compose,
    build_analysis_queue,
    build_checkpoint_pool,
    build_http_client,
    build_send_chat_message,
    build_server_client,
)
from heymoa_ai.platform.bootstrap.services import Services
from heymoa_ai.platform.config.settings import (
    DatabaseSettings,
    LlmSettings,
    RuntimeSettings,
    ServerSettings,
    Settings,
)
from heymoa_ai.platform.db.embeddings import DIMENSIONS, PgEmbeddingStore
from heymoa_ai.platform.db.engine import create_engine as create_async_engine
from heymoa_ai.platform.db.engine import create_session_factory
from heymoa_ai.platform.llm.graph_runtime import GraphRuntime
from heymoa_ai.platform.llm.models import build_chat_model, build_embeddings

OUR_NOTE = "0NOTE00000001"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"


def app_settings(
    database_url: str,
    *,
    server_base_url: str = "http://server",
    approval_timeout_seconds: float = 300.0,
) -> Settings:
    """통합 테스트가 쓰는 설정입니다.

    설정이 영역별로 나뉘어서 매번 세 겹을 쓰면 무엇을 검증하는 테스트인지가 조립에 묻힙니다.
    `server_base_url`은 요청의 `callbackUrl` origin과 같아야 202가 나옵니다.

    LLM 키는 더미입니다 — lifespan이 클라이언트를 항상 만드는데 키가 비면 기동이 죽고,
    테스트는 그 클라이언트를 부르지 않아 네트워크를 안 탑니다.
    """
    return Settings(
        database=DatabaseSettings(url=database_url),
        server=ServerSettings(
            base_url=server_base_url,
            internal_token=SecretStr("internal-token"),
        ),
        llm=LlmSettings(api_key=SecretStr("sk-test")),
        runtime=RuntimeSettings(approval_timeout_seconds=approval_timeout_seconds),
    )


def compose_fake(
    *,
    analyzer: TranscriptAnalyzer | None = None,
    chat_model: BaseChatModel | None = None,
    embedder: TranscriptEmbedder | None = None,
    embeddings: Any = None,
    callback: httpx.AsyncBaseTransport | None = None,
    server: httpx.AsyncBaseTransport | None = None,
    external: httpx.AsyncBaseTransport | None = None,
) -> Compose:
    """가짜를 끼운 조립 함수를 만듭니다. `create_app(settings, build=compose_fake(...))`.

    **프로덕션 `compose`에 갈아끼우기 인자를 두지 않으려고 여기 있습니다.** 대역은 테스트가
    갖는 것이 맞습니다. 배선 자체는 `di`의 `build_*`를 그대로 써서 프로덕션과 안 갈라집니다.

    비운 인자는 설정대로 실제 구현을 만듭니다. LLM은 키만 있으면 만들어지고 부르지 않으면
    네트워크를 안 탑니다.
    """

    @asynccontextmanager
    async def build(settings: Settings) -> AsyncGenerator[Services, None]:
        engine = create_async_engine(settings.database)
        session_factory = create_session_factory(engine)
        client = build_http_client(settings.server, callback)
        server_client = build_server_client(settings.server, server)

        vectors = embeddings if embeddings is not None else build_embeddings(settings.llm)
        store = PgEmbeddingStore(session_factory)
        model = chat_model or build_chat_model(settings.llm)
        graph = analyzer or LangGraphAnalyzer(
            GraphRuntime(model), embedder or OpenAIEmbedder(vectors, store)
        )
        queue = build_analysis_queue(
            settings.server,
            settings.runtime.analysis_workers,
            graph,
            client,
            PgResultStore(session_factory),
        )
        await queue.start()

        pool = build_checkpoint_pool(settings.database)
        await pool.open(wait=False)
        saver = AsyncPostgresSaver(pool)
        approvals = InProcessApprovalRegistry(settings.runtime.approval_timeout_seconds)
        send_chat_message = build_send_chat_message(
            settings.server,
            GraphRuntime(model),
            server_client,
            saver,
            ChatDeps(
                context_client=HttpContextClient(server_client, token=settings.server.token),
                embeddings=vectors,
                store=store,
                external_transport=external,
            ),
            approvals,
        )
        await saver.setup()
        try:
            yield Services(
                analysis=AnalysisServices(server=settings.server, queue=queue),
                chat=ChatServices(approvals=approvals, send_chat_message=send_chat_message),
            )
        finally:
            await queue.stop()
            await pool.close()
            await server_client.aclose()
            await client.aclose()
            await engine.dispose()

    return build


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


class _FakeEmbeddings:
    """질문과 문서를 같은 규칙으로 벡터화합니다.

    "결제"가 들어간 텍스트만 첫 차원을 1로 둬서, 검색이 그것을 위로 올립니다.
    """

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        head = 1.0 if "결제" in text else 0.0
        return [head, 1.0, *([0.0] * (DIMENSIONS - 2))]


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
