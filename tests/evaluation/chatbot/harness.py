"""챗봇 케이스 하나를 실제 모델로 돌려 턴별 결과를 만듭니다.

pytest fixture(`tests/evaluation/conftest.py`)와 데이터셋 실행 스크립트
(`scripts/run_chatbot_eval.py`)가 **같은 함수**로 답을 만듭니다. 두 곳이 답을 따로
만들면 게이트와 스코어가 서로 다른 것을 재게 됩니다.

전사·노트는 전부 합성입니다. `heymoa-server`와 검색은 대역으로 세웁니다.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.dto.turn_events import TextDelta, ToolFinished, ToolStarted
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.search import SearchHit
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.runner import LangGraphAgentRunner
from heymoa.infrastructure.config.policies import load_chat_policy, load_prompts
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.context import TurnScopedContexts
from heymoa.infrastructure.llm.prompts import LangfusePrompts, PromptSource, StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolDeps
from tests.evaluation.chatbot.evidence import evidence
from tests.evaluation.chatbot.loading import ChatCase

__all__ = ["TurnRun", "build_models", "build_prompts", "run_case"]

Capture = Callable[[str], None]
"""모델에게 흘러간 근거 한 조각을 기록합니다. 중복 제거·순서 유지는 호출부가 맡습니다."""


@dataclass(frozen=True, slots=True)
class TurnRun:
    """한 턴의 실제 결과입니다. 평가가 이걸 봅니다."""

    answer: str
    tools: list[str]
    results: list[tuple[str, str, str]]
    """(도구 이름, status, summary) — 검색이 진짜 hit를 냈는지 봅니다."""

    failed: str | None
    contexts: list[str]
    """이 턴까지 모델에게 실제로 흘러간 근거의 누적 스냅숏입니다. 채점은 이것만 봅니다 —
    골든 케이스에서 재구성하지 않아서 주입 배선이 바뀌어도 코퍼스가 조용히 안 어긋납니다.
    """

    tool_args: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    """계약 이름 → 그 턴에 모델이 넘긴 인자들. **턴마다 새로 만듭니다** — 누적하면
    2턴이 1턴의 인자를 물려받아 도구를 안 불러도 통과합니다.
    """


def build_models(settings: Settings) -> ModelRegistry:
    return ModelRegistry(settings.llm.api_key.get_secret_value(), settings.llm.api_base)


def build_prompts(settings: Settings) -> PromptSource:
    """**Langfuse를 켜면 평가가 production 프롬프트를 검증합니다.**"""
    fallbacks = load_prompts()
    if settings.observability.tracing_enabled:
        return LangfusePrompts(fallbacks)
    return StaticPrompts(fallbacks)


def context_transport(case: ChatCase) -> httpx.MockTransport:
    """heymoa-server 대역. 노트 컨텍스트와 워크스페이스 목록을 케이스대로 돌려줍니다.

    **여기서 근거를 기록하지 않습니다.** 모델이 실제로 받은 것은 `EvidenceCallback`이 잡습니다 —
    이 자리에서 잡으려면 도구·컨텍스트 조립이 하는 변환(목록 포맷·전사 자르기)을 손으로
    재현해야 하고, 변환이 하나 늘 때마다 어긋납니다 (APP-179).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "/workspaces/" in request.url.path:
            return httpx.Response(
                200,
                json={"success": True, "data": {"notes": case.workspace_notes}, "error": None},
            )
        # `/notes/{id}/context` — path의 note_id를 봅니다. workspace에서 모델이 검색 결과의
        # 노트를 `notes.read`로 확인할 때, 요청한 노트를 돌려줘야 실제 서비스와 같습니다.
        note_id = request.url.path.rstrip("/").split("/")[-2]
        note = case.note_bodies.get(note_id, case.note or {})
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


class FakeSearch:
    """검색 결과를 케이스가 준 대로 돌려줍니다.

    **실제 pgvector가 아닙니다.** 평가가 보는 건 임베딩 검색의 정확도가 아니라 모델의
    행동입니다 — 본문 질문에 `transcripts.search`를 고르는가, 결과에 근거해 답하는가.
    그래서 DB 없이 미리 심은 hit를 돌려줘서 모델이 진짜 결과를 받은 것처럼 굴게 합니다.

    **검색어가 hit 본문과 단어를 공유할 때만 답합니다.** 항상 주면 모델이 `query="회의"`처럼
    핵심어 없는 값으로 불러도 hit가 나와서, 무엇을 검색했는지가 검증되지 않습니다.
    """

    def __init__(self, hits: list[dict[str, Any]]) -> None:
        self._hits = [
            SearchHit(note_id=str(h["noteId"]), text=str(h["text"]), start_ms=int(h["startMs"]))
            for h in hits
        ]
        self._joined = " ".join(str(h["text"]) for h in hits)

    async def reindex(self, note_id: str, chunks: Sequence[Any]) -> None:
        """평가는 색인을 안 합니다. hit를 미리 들고 시작합니다."""

    async def find_similar(self, scope: Any, query: str, limit: int) -> list[SearchHit]:
        # **부분 문자열로 봅니다.** 정확 토큰 비교는 조사에서 깨집니다 — 검색어 "리팩터링"이
        # 본문 "리팩터링은"과 안 맞아 올바른 검색을 틀렸다고 봅니다.
        if not any(len(w) >= 2 and w in self._joined for w in query.split()):
            return []
        ids = set(scope.note_ids)
        # 실제 구현처럼 limit을 지킵니다 — 안 지키면 모델이 limit=0으로 잘못 불러도
        # 평가만 hit를 줘서 실제 경로와 갈라집니다.
        return [hit for hit in self._hits if hit.note_id in ids][:limit]


class EvidenceCallback(BaseCallbackHandler):
    """**모델이 실제로 받은 메시지**를 근거로 기록합니다.

    모델을 감싸지 않고 콜백으로 붙는 이유는, 감싸면 `ChatOpenAI`의 `Runnable` 성질이
    사라져서 Langfuse 프롬프트 링크 분기(`isinstance(model, Runnable)`)를 건너뛰기
    때문입니다 (PR #75 리뷰 1회차 P2). 콜백은 모델 객체를 그대로 둡니다.

    도구 결과든 주입된 컨텍스트든 모델에게 가려면 이 훅을 지나므로, 중간 변환이 몇 개든
    근거가 자동으로 따라갑니다 (APP-179).
    """

    def __init__(self, capture: Capture) -> None:
        super().__init__()
        self._capture = capture

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[Any]], **kwargs: Any
    ) -> None:
        for batch in messages:
            for text in evidence(batch):
                self._capture(text)


async def run_case(case: ChatCase, settings: Settings) -> list[TurnRun]:
    """케이스 하나를 멀티턴으로 돌리고 턴별 결과를 돌려줍니다.

    **운영 채팅과 같은 설정으로 답을 만듭니다** (APP-236). 모델과 추론 강도는 `profiles.yml`이
    정하므로, 정책을 그대로 읽는 것이 곧 운영과 같게 재는 것입니다.
    """
    # 실행 중에 모델에게 흘러간 근거를 여기 누적합니다. 중복은 첫 등장만 남기고 순서를 지킵니다.
    captured: list[str] = []
    seen: set[str] = set()

    def capture(text: str) -> None:
        if text and text not in seen:
            seen.add(text)
            captured.append(text)

    callback_factory = observability.build_callback_factory(settings.observability)
    client = httpx.AsyncClient(transport=context_transport(case), base_url="http://server")
    # 트레이싱 콜백에 근거 캡처를 얹습니다. 모델은 그대로 둡니다.
    runner = LangGraphAgentRunner(
        load_chat_policy(),
        build_models(settings),
        build_prompts(settings),
        default_catalog(),
        ToolDeps(search=FakeSearch(case.search_hits)),  # type: ignore[arg-type]
        TurnScopedContexts(HttpContextSource(client, "eval")),
        InMemorySaver(),
        lambda: [*callback_factory(), EvidenceCallback(capture)],
    )
    try:
        return [await _run_turn(runner, case, turn.user, captured) for turn in case.turns]
    finally:
        await client.aclose()


async def _run_turn(
    runner: LangGraphAgentRunner, case: ChatCase, message: str, captured: list[str]
) -> TurnRun:
    chat_turn = ChatTurn(
        chat_id=f"eval-{case.name}",
        message=message,
        scope=case.profile,  # type: ignore[arg-type]
        workspace_id="0WSEVAL000001",
        note_id="0NOTEA0000001" if case.profile == "note" else None,
    )
    async with runner.session(chat_turn, ToolCredentials({})) as session:
        events = [event async for event in session.stream(None)]

    answer: list[str] = []
    tools: list[str] = []
    results: list[tuple[str, str, str]] = []
    tool_args: dict[str, list[dict[str, Any]]] = {}
    names: dict[str, str] = {}  # toolCallId → 이름. ToolFinished엔 이름이 없다
    failed: str | None = None
    for event in events:
        if isinstance(event, TextDelta):
            answer.append(event.delta)
        elif isinstance(event, ToolStarted):
            tools.append(event.tool)
            names[event.tool_call_id] = event.tool
            tool_args.setdefault(event.tool, []).append(dict(event.args or {}))
        elif isinstance(event, ToolFinished):
            name = names.get(event.tool_call_id, "?")
            results.append((name, event.status, event.summary or ""))
        elif type(event).__name__ == "TurnFailed":
            failed = getattr(event, "code", "?")
    # 컨텍스트는 매 턴 다시 읽히고 이전 턴 도구 결과는 히스토리로 남습니다. 그래서 턴 i의
    # 근거는 턴 i까지 누적된 캡처입니다. 그 시점 스냅숏을 넣습니다 (이후 턴 캡처가 안 섞이게).
    return TurnRun("".join(answer), tools, results, failed, list(captured), tool_args)
