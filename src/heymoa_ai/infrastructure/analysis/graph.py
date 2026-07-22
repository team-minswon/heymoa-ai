from typing import Any, Protocol, TypedDict

import httpx
import openai
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.domain.errors import AnalysisFailedError, AnalysisTimeoutError
from heymoa_ai.infrastructure.analysis.sections import SECTIONS, Section
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["LangGraphAnalyzer"]

TIMEOUTS = (TimeoutError, openai.APITimeoutError, httpx.TimeoutException)
"""`openai.APITimeoutError`는 `TimeoutError` 하위가 아니다. 따로 적어야 잡힌다.

`asyncio.TimeoutError`는 3.11부터 `TimeoutError`와 같은 것이라 노드 제한 시간은 첫 항목에 걸린다.
"""


def _is_timeout(exc: BaseException) -> bool:
    """LangChain이 원인을 감싸서 올려보내는 경우가 있어 체인을 따라간다."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TIMEOUTS):
            return True
        current = current.__cause__ or current.__context__
    return False


RETRY = RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)
"""LangGraph 기본 정책은 RuntimeError·ValueError를 코드 버그로 보고 재시도하지 않는다."""

NODE_TIMEOUT = 180.0


class ChatModel(Protocol):
    """LangChain 쪽 시그니처가 넓어서 positional-only + kwargs로 열어야 `ChatOpenAI`가 맞는다."""

    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any: ...


class _State(TypedDict, total=False):
    transcript: str
    overview: str
    action_items: str
    insights: str


class LangGraphAnalyzer:
    def __init__(self, model: ChatModel) -> None:
        self._model = model
        self._graph = self._build()

    async def analyze(self, transcript: Transcript) -> AnalysisResult:
        try:
            final = await self._graph.ainvoke({"transcript": transcript.to_markdown()})
        except Exception as exc:
            failure = AnalysisTimeoutError if _is_timeout(exc) else AnalysisFailedError
            raise failure(str(exc)) from exc
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )

    def _build(self) -> Any:
        graph = StateGraph(_State)
        for section in SECTIONS:
            graph.add_node(
                section.key, self._make_node(section), retry_policy=RETRY, timeout=NODE_TIMEOUT
            )
            # START에서 각각 이어야 동시에 돈다. 체인으로 이으면 순차가 된다.
            graph.add_edge(START, section.key)
            graph.add_edge(section.key, END)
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
