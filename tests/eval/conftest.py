"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`OPENAI_API_KEY`가 없으면 통째로 건너뜁니다. `-m 'not eval'`이 기본이라 명시해야만 돕니다.
"""

from collections.abc import Awaitable, Callable, Iterator, Sequence
from typing import Any

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.graph_runtime import GraphRuntime
from heymoa_ai.infrastructure.llm import build_chat_model
from heymoa_ai.infrastructure.tracing import build_tracing_callback_factory, flush_tracing
from heymoa_ai.presentation.di import build_prompt_source

from .cases import CASES

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]

_CASE_NAMES = {id(case.transcript): case.name for case in CASES}
"""Langfuse에서 `eval-{이름}`으로 지난 실행을 다시 찾기 위한 조회표입니다.

`id(transcript)`는 실행마다 바뀌므로 run_key로 쓰면 안 됩니다 — 케이스가 정한
안정적인 이름으로 바꿔줍니다. 표에 없는 전사(직접 만든 것)는 `eval-unknown`이 됩니다.
"""


@pytest.fixture(scope="session")
def analyzer() -> Iterator[LangGraphAnalyzer]:
    """콜백을 직접 붙입니다. 앱은 lifespan에서 붙이는데 여기는 그 경로를 안 지납니다.

    안 붙이면 `LANGFUSE_ENVIRONMENT=eval`로 돌려도 trace가 하나도 안 생깁니다.
    끝에 `flush_tracing()`을 부르는 이유 — pytest는 짧게 살다 죽어서, 배치가
    나가기 전에 프로세스가 끝나면 보낸 적이 없는 것과 같습니다.
    """
    # 환경변수만 보면 `.env`에만 키를 넣은 사람은 이유도 모른 채 건너뛰게 됩니다.
    settings = Settings()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없다")
    # 프롬프트 소스를 넘겨야 eval이 Langfuse production 프롬프트를 검증합니다.
    # 키가 없으면 `StaticPrompts`라 코드 상수로 도는, 지금과 같은 동작입니다.
    yield LangGraphAnalyzer(
        GraphRuntime(
            build_chat_model(settings.llm, settings.llm.reasoning_effort),
            prompts=build_prompt_source(settings),
            callback_factory=build_tracing_callback_factory(settings.observability),
        )
    )
    flush_tracing()


@pytest.fixture(scope="session")
def analyze(analyzer: LangGraphAnalyzer) -> Analyze:
    """전사 하나당 한 번만 호출합니다. 케이스마다 부르면 비용이 배로 듭니다."""
    cache: dict[int, AnalysisResult] = {}

    async def run(transcript: Transcript) -> AnalysisResult:
        key = id(transcript)
        if key not in cache:
            name = _CASE_NAMES.get(key, "unknown")
            cache[key] = await analyzer.analyze(transcript, run_key=f"eval-{name}")
        return cache[key]

    return run


# ── 챗봇 eval ────────────────────────────────────────────────────────────

import httpx  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from heymoa_ai.domain.entities.chat import (  # noqa: E402
    ChatTurn,
    TextDelta,
    ToolFinished,
    ToolStarted,
)
from heymoa_ai.infrastructure.chat.graph import LangGraphChatAgent  # noqa: E402
from heymoa_ai.infrastructure.chat.tools.providers.notes import MAX_TRANSCRIPT_CHARS  # noqa: E402
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps  # noqa: E402
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient  # noqa: E402
from heymoa_ai.infrastructure.store.embeddings import SearchHit  # noqa: E402

from .chat_cases import ChatCase  # noqa: E402

Capture = Callable[[str], None]
"""모델에게 흘러간 근거 한 조각을 기록합니다. 중복 제거·순서 유지는 호출부가 맡습니다."""


class _TurnRun:
    """한 턴의 실제 결과입니다. eval이 이걸 봅니다."""

    def __init__(
        self,
        answer: str,
        tools: list[str],
        results: list[tuple[str, str, str]],
        failed: str | None,
        contexts: list[str],
    ) -> None:
        self.answer = answer
        self.tools = tools
        self.results = results  # (도구 이름, status, summary) — 검색이 진짜 hit를 냈는지 본다
        self.failed = failed
        # 이 턴까지 모델에게 실제로 흘러간 근거의 누적 스냅숏입니다. 채점은 이것만 봅니다 —
        # 골든 케이스에서 재구성하지 않아서 주입 배선이 바뀌어도 코퍼스가 조용히 어긋나지 않습니다.
        self.contexts = contexts


def _context_transport(case: ChatCase, capture: Capture) -> httpx.MockTransport:
    """heymoa-server 대역. 노트 컨텍스트와 워크스페이스 목록을 케이스대로 돌려줍니다.

    서빙하면서 모델에게 흘러갈 근거를 `capture`로 기록합니다 — NoteIndex가 프롬프트에 넣는
    노트 제목, WholeNote·`notes.read`가 넣는 노트 제목·전사·요약이 그 대상입니다.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "/workspaces/" in request.url.path:
            # NoteIndex·`notes.list`가 목록을 프롬프트에 넣습니다. 제목만 기록하면 날짜·상태·
            # 요약 유무를 짚은 정상 답이 근거 없음으로 판정됩니다 — 프롬프트에 실리는 필드를
            # 전부 기록합니다(`NoteIndex.assemble`과 같은 필드).
            for note in case.workspace_notes:
                fields = [
                    str(note.get(key, ""))
                    for key in ("title", "createdAt", "meetingStatus", "hasAnalysis")
                ]
                if any(fields):
                    capture(" ".join(f for f in fields if f))
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {"notes": case.workspace_notes},
                    "error": None,
                },
            )
        # `/notes/{id}/context` — path의 note_id를 봅니다. workspace에서 모델이 검색 결과의
        # 노트를 `notes.read`로 확인할 때, 요청한 노트를 돌려줘야 실제 서비스와 같습니다.
        note_id = request.url.path.rstrip("/").split("/")[-2]
        note = case.note_bodies.get(note_id, case.note or {})
        # WholeNote와 `notes.read`가 이 응답으로 제목·전사·요약을 프롬프트에 넣습니다.
        if title := note.get("title"):
            capture(str(title))
        # 도구가 전사를 `MAX_TRANSCRIPT_CHARS`에서 자릅니다. 자르기 전 전문을 기록하면
        # 모델이 못 본 뒤쪽을 근거로 인정해 환각이 통과합니다 — 같은 길이로 자릅니다.
        transcript = "\n".join(str(line) for line in note.get("transcript", []))
        if transcript:
            capture(transcript[:MAX_TRANSCRIPT_CHARS])
        analysis = note.get("analysis")
        if analysis:
            for key in ("overview", "actionItems", "insights"):
                if value := analysis.get(key):
                    capture(str(value))
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": note_id,
                    "title": note.get("title", ""),
                    "meetingStatus": note.get("meetingStatus", "ENDED"),
                    "transcript": [
                        {"text": line, "startMs": i * 30000}
                        for i, line in enumerate(note.get("transcript", []))
                    ],
                    "analysis": note.get("analysis"),
                },
                "error": None,
            },
        )

    return httpx.MockTransport(handler)


class _FakeStore:
    """검색 결과를 케이스가 준 대로 돌려줍니다.

    **실제 pgvector가 아닙니다.** eval이 보는 건 임베딩 검색의 정확도가 아니라 모델의 행동입니다 —
    본문 질문에 `transcripts.search`를 고르는가, 검색 결과에 근거해 답하는가. 그래서 DB 없이
    미리 심은 hit를 돌려줘서, 모델이 진짜 검색 결과를 받은 것처럼 굴게 합니다.
    """

    def __init__(self, hits: list[dict[str, Any]], capture: Capture) -> None:
        self._hits = [
            SearchHit(note_id=str(h["noteId"]), text=str(h["text"]), start_ms=int(h["startMs"]))
            for h in hits
        ]
        self._capture = capture

    async def search(
        self, note_ids: Sequence[str], vector: list[float], limit: int = 5
    ) -> list[SearchHit]:
        # 영벡터(무의미한 검색어)면 hit를 안 줍니다 — 실제 검색이 관련 결과를 못 내는 상황.
        if not any(vector):
            return []
        ids = set(note_ids)
        # 실제 `PgEmbeddingStore.search`처럼 limit을 지킵니다 — 안 지키면 모델이 limit=0으로
        # 잘못 불러도 eval만 hit를 줘서 실제 경로와 갈라집니다.
        returned = [hit for hit in self._hits if hit.note_id in ids][:limit]
        # 요청받은 것이 아니라 실제 반환분만 기록합니다 — 모델이 본 검색 근거가 이것입니다.
        for hit in returned:
            self._capture(hit.text)
        return returned


class _FakeEmbeddings:
    """검색어가 hit 본문과 **단어를 공유할 때만** 관련 벡터를 냅니다.

    실제 pgvector는 검색어 임베딩으로 결과가 갈립니다. 항상 같은 벡터를 주면 모델이
    `query="회의"`처럼 본문 핵심어 없는 값으로 불러도 스토어가 hit를 줘서, 무엇을 검색했는지가
    검증되지 않습니다. 완전한 의미 검색은 아니지만 — 검색어에 본문 단어가 없으면 영벡터라
    hit가 안 나옵니다.
    """

    def __init__(self, hit_texts: list[str]) -> None:
        self._joined = " ".join(hit_texts)

    async def aembed_query(self, text: str) -> list[float]:
        # **부분 문자열로 봅니다.** 정확 토큰 비교는 조사에서 깨집니다 — 검색어 "리팩터링"이
        # 본문 "리팩터링은"과 안 맞아 올바른 검색을 틀렸다고 봅니다. 검색어의 두 글자 이상
        # 조각이 본문 어딘가에 있으면 관련으로 칩니다. 완전한 의미 검색은 아니지만, 본문
        # 핵심어가 없는 검색어("회의")는 여전히 걸러집니다.
        relevant = any(len(w) >= 2 and w in self._joined for w in text.split())
        return [1.0, *([0.0] * 1535)] if relevant else [0.0] * 1536


@pytest.fixture(scope="session")
def chat_settings() -> Settings:
    settings = Settings()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없다")
    return settings


@pytest.fixture(scope="session")
def run_chat(chat_settings: Settings):  # type: ignore[no-untyped-def]
    """케이스 하나를 멀티턴으로 돌리고 턴별 결과를 돌려줍니다.

    케이스마다 한 번만 돕니다 — 다시 부르면 비용이 배로 듭니다.
    **끝에 `flush_tracing()`을 부릅니다** — analyzer fixture와 같은 이유입니다.
    안 부르면 그래프 내부 trace가 버퍼에 남은 채 pytest가 죽어 Langfuse에 안 남습니다.
    """
    # 실제 임베딩은 안 씁니다 — 검색은 `_FakeStore`가 미리 심은 hit로 답합니다.
    # **운영 채팅과 같은 설정으로 답을 만듭니다** (APP-236). `chat_effort`를 빠뜨리면 eval이
    # 분석용 추론 강도로 답을 만들어 채점하게 되고, 채팅 강도를 낮췄을 때 생기는 품질
    # 저하가 여기서 초록불로 남습니다 — 재는 대상이 운영과 다른 것입니다.
    runtime = GraphRuntime(
        build_chat_model(chat_settings.llm, chat_settings.llm.chat_effort),
        prompts=build_prompt_source(chat_settings),
        callback_factory=build_tracing_callback_factory(chat_settings.observability),
    )
    cache: dict[str, list[_TurnRun]] = {}

    async def run(case: ChatCase) -> list[_TurnRun]:
        if case.name in cache:
            return cache[case.name]
        # 실행 중에 모델에게 흘러간 근거를 여기 누적합니다. 중복은 첫 등장만 남기고 순서를 지킵니다.
        captured: list[str] = []
        seen: set[str] = set()

        def capture(text: str) -> None:
            if text and text not in seen:
                seen.add(text)
                captured.append(text)

        client = httpx.AsyncClient(
            transport=_context_transport(case, capture), base_url="http://server"
        )
        context_client = HttpContextClient(client, token="eval")  # noqa: S106
        deps = ChatDeps(
            context_client=context_client,
            embeddings=_FakeEmbeddings([str(h["text"]) for h in case.search_hits]),
            store=_FakeStore(case.search_hits, capture),  # type: ignore[arg-type]
        )
        agent = LangGraphChatAgent(runtime, context_client, InMemorySaver(), deps)

        runs: list[_TurnRun] = []
        for turn in case.turns:
            answer: list[str] = []
            tools: list[str] = []
            results: list[tuple[str, str, str]] = []
            names: dict[str, str] = {}  # toolCallId → 이름. ToolFinished엔 이름이 없다
            failed: str | None = None
            chat_turn = ChatTurn(
                chat_id=f"eval-{case.name}",
                message=turn.user,
                scope=case.profile,  # type: ignore[arg-type]
                workspace_id="0WSEVAL000001",
                note_id="0NOTEA0000001" if case.profile == "note" else None,
                chat_kind="personal",
                credentials={},
            )
            async for event in agent.stream(chat_turn):
                if isinstance(event, TextDelta):
                    answer.append(event.delta)
                elif isinstance(event, ToolStarted):
                    tools.append(event.tool)
                    names[event.tool_call_id] = event.tool
                elif isinstance(event, ToolFinished):
                    name = names.get(event.tool_call_id, "?")
                    results.append((name, event.status, event.summary or ""))
                elif type(event).__name__ == "TurnFailed":
                    failed = getattr(event, "code", "?")
            # 컨텍스트는 매 턴 다시 읽히고 이전 턴 도구 결과는 히스토리로 남습니다. 그래서 턴 i의
            # 근거는 턴 i까지 누적된 캡처입니다. 그 시점 스냅숏을 넣습니다 (이후 턴 캡처가 안 섞이게).
            runs.append(_TurnRun("".join(answer), tools, results, failed, list(captured)))
        cache[case.name] = runs
        await client.aclose()
        return runs

    yield run
    flush_tracing()
