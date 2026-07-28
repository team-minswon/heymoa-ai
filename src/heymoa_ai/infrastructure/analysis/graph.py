import asyncio
import logging
from collections.abc import Callable
from typing import Any, Protocol, TypedDict, cast

import httpx
import openai
from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langgraph.errors import NodeTimeoutError
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript, TranscriptSegment
from heymoa_ai.domain.errors import AnalysisFailedError, AnalysisTimeoutError
from heymoa_ai.infrastructure.analysis.embedding import TranscriptEmbedder
from heymoa_ai.infrastructure.analysis.sections import SECTIONS, Section
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.llm import CachedPrompt
from heymoa_ai.infrastructure.metrics import TurnMetrics
from heymoa_ai.infrastructure.prompts import resolve_prompt

__all__ = ["LangGraphAnalyzer"]

logger = logging.getLogger(__name__)

TIMEOUTS = (TimeoutError, NodeTimeoutError, openai.APITimeoutError, httpx.TimeoutException)
"""셋 다 `TimeoutError` 하위가 아니라서 하나씩 적어야 합니다.

`NodeTimeoutError`는 `add_node(timeout=...)`가 발동할 때, `APITimeoutError`는 provider
클라이언트 타임아웃일 때 나옵니다. 빠뜨리면 타임아웃이 `LLM_PROVIDER_ERROR`로 나가서
server가 재시도할 가치를 판단하지 못합니다.
"""


def _node_name(key: str) -> str:
    """노드 이름은 상태 키와 다릅니다. trace에서 무엇을 하는 단계인지 읽히게 동사를
    앞에 둡니다 — 상태 키(`overview`)를 그대로 쓰면 명사가 됩니다."""
    return f"generate-{key.replace('_', '-')}"


def _is_timeout(exc: BaseException) -> bool:
    """LangChain이 원인을 감싸서 올려보내는 경우가 있어 체인을 따라갑니다."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TIMEOUTS):
            return True
        current = current.__cause__ or current.__context__
    return False


RETRY = RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)
"""LangGraph 기본 정책은 RuntimeError·ValueError를 코드 버그로 보고 재시도하지 않습니다."""

NODE_TIMEOUT = 180.0

EMBED_NODE = "embed-transcript"

EMBED_TIMEOUT = 60.0
"""**`add_node(timeout=)`을 쓰면 안 됩니다.**

그건 노드 코루틴을 취소하고 `NodeTimeoutError`를 **노드 밖에서** 올려서, 노드 안의
`try/except`가 볼 자리에 없습니다. 그러면 임베딩 지연 하나가 `AnalysisTimeoutError`가 되고
`TIMEOUT` callback으로 나가서, **이미 돈을 다 쓴 요약을 버리고 server가 처음부터 재시도합니다.**

여기서 `asyncio.wait_for`로 감싸야 우리가 삼킬 수 있습니다.
"""

FEATURE = "analysis"
"""Langfuse 프로젝트 하나에 분석과 채팅이 같이 쌓입니다. 이 값으로 갈라 봅니다."""

RUN_NAME = "analyze-transcript"
"""Langfuse 이름 규칙 — 동사가 앞에 오고, 실행마다 바뀌는 값은 넣지 않습니다.
`analyze-transcript-01JABC`처럼 매번 달라지는 값을 넣으면 이름으로 필터가 안 됩니다.
그런 값(`run_key` 등)은 `metadata`로 보냅니다."""


class ChatModel(Protocol):
    """LangChain 쪽 시그니처가 넓어서 positional-only + kwargs로 열어야 `ChatOpenAI`가 맞습니다."""

    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any: ...


class _State(TypedDict, total=False):
    transcript: str
    """요약 노드 셋이 쓰는 markdown입니다.

    아래 `segments`와 같은 내용을 두 모양으로 담습니다.

    ponytail: 그래서 trace 입력이 두 배입니다. 요약 노드가 `segments`에서 직접 렌더하게
    바꾸면 사라지는데, 그건 요약 노드 셋을 다 건드리는 일이라 여기서는 안 합니다
    """

    segments: tuple[TranscriptSegment, ...]
    """임베딩 노드가 씁니다. 시각이 필요해서 markdown으로는 안 됩니다."""

    note_id: str
    """임베딩의 멱등 키입니다. **`run_key`(=`analysis_id`)가 아닙니다** —
    재분석하면 `analysis_id`는 바뀌고 `note_id`는 그대로라, `run_key`로 지우면 행이 쌓입니다."""

    embedding_error: str
    """임베딩이 실패한 이유입니다. **노드가 로그를 안 남기는 대신 여기에 담습니다** —
    `AGENTS.md`가 "노드 안에 로그를 넣지 않습니다"라고 정했고, 그 근거인 "그래프 내부는
    Langfuse가 본다"가 **삼킨 예외에서는 성립하지 않습니다.** 노드가 성공으로 끝나서
    trace에 아무것도 안 남기 때문입니다. 출력으로 올려 trace와 로그 양쪽에 남깁니다.
    """

    overview: str
    action_items: str
    insights: str


class _Output(TypedDict, total=False):
    """그래프가 돌려주는 것. **전사를 뺀 이유가 있습니다.**

    `_State`를 그대로 출력으로 쓰면 최종 상태에 전사가 남아 있어서, 관측 도구의
    trace 출력에 입력이 통째로 한 번 더 실립니다. 회의 녹취가 두 배로 나가고
    "한눈에 결과를 본다"는 목적도 깨집니다.
    """

    overview: str
    action_items: str
    insights: str
    embedding_error: str


class LangGraphAnalyzer:
    def __init__(
        self,
        model: ChatModel,
        callback_factory: Callable[[], list[Any]] | None = None,
        embedder: TranscriptEmbedder | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._model = model
        # 실행마다 새 핸들러입니다. 하나를 나눠 쓰면 `last_trace_id`가 남의 실행을
        # 가리켜서 지연 점수가 엉뚱한 trace에 붙습니다.
        self._callback_factory = callback_factory or list
        self._embedder = embedder
        self._settings = settings
        self._graph = self._build()

    async def analyze(
        self, transcript: Transcript, *, run_key: str, note_id: str = ""
    ) -> AnalysisResult:
        """`run_key`는 로그와 trace를 잇는 열쇠입니다. 없으면 trace가 익명 실행 더미가 됩니다."""
        # 이 실행 전용 콜백입니다. 끝난 뒤 여기서 trace id를 되받습니다.
        callbacks = self._callback_factory()
        config = {
            "run_name": RUN_NAME,
            "metadata": {"feature": FEATURE, "run_key": run_key, "langfuse_tags": [FEATURE]},
            "callbacks": callbacks,
        }
        metrics = TurnMetrics(feature=FEATURE, run_key=run_key)
        outcome = "error"
        try:
            final = await self._collect(transcript, note_id, config, metrics)
            outcome = "ok"
        except Exception as exc:
            # 이름을 `failure`로 두지 않습니다 — 아래 임베딩 실패 walrus가 같은 이름을 써서
            # 타입이 섞입니다.
            failure_type = AnalysisTimeoutError if _is_timeout(exc) else AnalysisFailedError
            raise failure_type(str(exc)) from exc
        finally:
            metrics.bind_trace(callbacks)
            metrics.done(outcome)
        # 임베딩 실패는 여기서만 로그로 나갑니다. 노드는 사실만 state에 담습니다.
        if failure := final.get("embedding_error"):
            logger.warning(
                "전사 임베딩에 실패했습니다. 요약은 정상입니다: note_id=%s %s", note_id, failure
            )
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )

    async def _collect(
        self,
        transcript: Transcript,
        note_id: str,
        config: dict[str, Any],
        metrics: TurnMetrics,
    ) -> dict[str, Any]:
        """`ainvoke` 대신 `astream(updates)`로 받습니다.

        **섹션 셋이 병렬이라 첫 섹션은 훨씬 먼저 끝납니다.** `ainvoke`는 셋이 다 끝나야
        돌아와서 그 시각을 알 수 없었습니다. `updates`는 노드가 끝나는 대로 흘려줍니다
        (0.30s / 1.01s / 1.80s로 실측했습니다 — APP-203).

        섹션이 아닌 노드(임베딩)는 첫 산출물로 세지 않습니다. 그건 부산물이라 유저가
        화면에서 보는 것과 무관합니다.

        모아서 돌려주는 값은 `ainvoke`가 주던 것과 같습니다 — 각 노드의 출력을 합칩니다.
        """
        merged: dict[str, Any] = {}
        payload = {
            "transcript": transcript.to_markdown(),
            "segments": transcript.segments,
            "note_id": note_id,
        }
        async for update in self._graph.astream(payload, config=config, stream_mode="updates"):
            if not isinstance(update, dict):
                continue
            for node, produced in update.items():
                if not isinstance(produced, dict):
                    continue
                merged.update(produced)
                if node != EMBED_NODE:
                    metrics.mark_output()
                    metrics.count_event()
        return merged

    def _build(self) -> Any:
        graph = StateGraph(_State, output_schema=_Output)
        depended_on = {key for section in SECTIONS for key in section.depends_on}
        for section in SECTIONS:
            name = _node_name(section.key)
            graph.add_node(name, self._make_node(section), retry_policy=RETRY, timeout=NODE_TIMEOUT)
            if section.depends_on:
                # 의존이 있으면 그 섹션 뒤에 붙습니다. 지시가 그 결과를 전제하기 때문입니다.
                for dependency in section.depends_on:
                    graph.add_edge(_node_name(dependency), name)
            else:
                # START에서 각각 이어야 동시에 돕니다. 체인으로 이으면 순차가 됩니다.
                graph.add_edge(START, name)
            # 뒤에 오는 것이 있으면 END로 안 잇습니다. 잇는 것은 잎뿐입니다.
            if section.key not in depended_on:
                graph.add_edge(name, END)
        # 재시도도 노드 타임아웃도 안 겁니다. 둘 다 실패를 우리 손 밖으로 내보냅니다 —
        # 재시도는 지연만 만들고, 노드 타임아웃은 예외를 노드 밖에서 올립니다.
        graph.add_node(EMBED_NODE, self._embed)
        graph.add_edge(START, EMBED_NODE)
        graph.add_edge(EMBED_NODE, END)
        return graph.compile()

    async def _embed(self, state: _State) -> dict[str, str]:
        """**실패를 여기서 삼킵니다.**

        요약이 본체고 임베딩은 부산물인데, 예외를 올리면 그래프 전체가 터지고
        `RunAnalysis`가 `FAILED` callback을 쏩니다 — 회의 요약이 임베딩 때문에
        통째로 날아갑니다. 병렬 노드 하나의 예외가 `ainvoke` 밖으로 그대로 나오는 것을
        확인했습니다.

        빠진 노트가 실제로 생기면 재적재 경로를 만듭니다.

        ponytail: 지금은 재적재 경로가 없습니다. 실패한 노트는 재분석 전까지 검색에 안 잡힙니다
        """
        note_id = state.get("note_id") or ""
        if self._embedder is None or not note_id:
            return {}
        try:
            # `TimeoutError`도 `Exception`이라 아래에서 같이 삼켜집니다. 이게 요점입니다.
            await asyncio.wait_for(
                self._embedder.embed(note_id, state.get("segments", ())), timeout=EMBED_TIMEOUT
            )
        except Exception as exc:
            # 로그는 서비스 경계(`analyze`)가 남깁니다. 노드 안에서는 사실만 담습니다.
            return {"embedding_error": f"{type(exc).__name__}: {exc}"}
        return {}

    def _make_node(self, section: Section) -> Any:
        async def node(state: _State) -> dict[str, str]:
            # 의존이 있으면 그 결과를 전사 뒤에 붙입니다. **지시가 그것을 전제합니다** —
            # `insights`의 "액션아이템과 겹치지 마라"는 액션아이템을 못 보면 못 지킵니다.
            prefix = state["transcript"] + "".join(
                f"\n\n---\n\n## 이미 뽑아 둔 {key}\n{state.get(key, '')}"
                for key in section.depends_on
            )
            # 동기 SDK 호출입니다. `to_thread`로 빼야 냉시작·캐시 미스에서 Langfuse 조회가
            # 이벤트 루프를 붙들지 않습니다 — 섹션 셋이 병렬로 돌 때 특히 중요합니다.
            resolved = await asyncio.to_thread(
                resolve_prompt, section.prompt_name, section.instruction, self._settings
            )
            prompt = CachedPrompt(prefix=prefix, instruction=resolved.text).render()
            if resolved.langfuse_prompt is not None:
                # 링크는 template의 on_chain_start에서만 등록됩니다 (LLM config metadata는 strip만 됨).
                # `from_template`이 아니라 메시지 인스턴스를 쓰는 이유: content의 `{}`(전사 중괄호)를
                # 변수로 오해하지 않고, `from_template`의 과거 링크 파손(langfuse#5374)을 피합니다.
                template = ChatPromptTemplate.from_messages([HumanMessage(content=prompt)])
                template.metadata = {"langfuse_prompt": resolved.langfuse_prompt}
                # 링크 경로의 model은 항상 실제 Runnable(ChatOpenAI)입니다. Protocol을 좁힙니다.
                message = await (template | cast(Runnable[Any, Any], self._model)).ainvoke({})
            else:
                message = await self._model.ainvoke(prompt)
            return {section.key: str(message.content).strip()}

        node.__name__ = section.key
        return node
