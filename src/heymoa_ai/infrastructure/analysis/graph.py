from typing import Any, Protocol, TypedDict

import httpx
import openai
from langgraph.errors import NodeTimeoutError
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.domain.errors import AnalysisFailedError, AnalysisTimeoutError
from heymoa_ai.infrastructure.analysis.sections import SECTIONS, Section
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["LangGraphAnalyzer"]

TIMEOUTS = (TimeoutError, NodeTimeoutError, openai.APITimeoutError, httpx.TimeoutException)
"""셋 다 `TimeoutError` 하위가 아니라서 하나씩 적어야 합니다.

`NodeTimeoutError`는 `add_node(timeout=...)`가 발동할 때, `APITimeoutError`는 provider
클라이언트 타임아웃일 때 나옵니다. 빠뜨리면 타임아웃이 `LLM_PROVIDER_ERROR`로 나가서
server가 재시도할 가치를 판단하지 못합니다.
"""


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


class LangGraphAnalyzer:
    def __init__(self, model: ChatModel, callbacks: list[Any] | None = None) -> None:
        self._model = model
        self._callbacks = callbacks or []
        self._graph = self._build()

    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult:
        """`run_key`는 로그와 trace를 잇는 열쇠입니다. 없으면 trace가 익명 실행 더미가 됩니다."""
        config = {
            "run_name": RUN_NAME,
            "metadata": {"feature": FEATURE, "run_key": run_key, "langfuse_tags": [FEATURE]},
            "callbacks": self._callbacks,
        }
        try:
            final = await self._graph.ainvoke(
                {"transcript": transcript.to_markdown()}, config=config
            )
        except Exception as exc:
            failure = AnalysisTimeoutError if _is_timeout(exc) else AnalysisFailedError
            raise failure(str(exc)) from exc
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )

    def _build(self) -> Any:
        graph = StateGraph(_State, output_schema=_Output)
        for section in SECTIONS:
            # 노드 이름은 상태 키와 다릅니다. trace에서 무엇을 하는 단계인지 읽히게
            # 동사를 앞에 둡니다 — 상태 키(`overview`)를 그대로 쓰면 명사가 됩니다.
            name = f"generate-{section.key.replace('_', '-')}"
            graph.add_node(name, self._make_node(section), retry_policy=RETRY, timeout=NODE_TIMEOUT)
            # START에서 각각 이어야 동시에 돕니다. 체인으로 이으면 순차가 됩니다.
            graph.add_edge(START, name)
            graph.add_edge(name, END)
        return graph.compile()

    def _make_node(self, section: Section) -> Any:
        async def node(state: _State) -> dict[str, str]:
            prompt = CachedPrompt(
                prefix=state["transcript"], instruction=section.instruction
            ).render()
            message = await self._model.ainvoke(prompt)
            return {section.key: str(message.content).strip()}

        node.__name__ = section.key
        return node
