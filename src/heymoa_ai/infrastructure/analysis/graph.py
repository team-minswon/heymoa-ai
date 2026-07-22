"""분석 그래프 — 세 항목을 동시에 만든다.

노드가 서로 다른 state 키를 쓰므로 reducer가 필요 없다.
checkpointer를 달지 않는다 — 일회성 실행이라 저장할 상태가 없다.
"""

from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.infrastructure.analysis.prompts import ACTION_ITEMS, INSIGHTS, OVERVIEW
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["LangGraphAnalyzer"]

RETRY = RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)
NODE_TIMEOUT = 180.0


class ChatModel(Protocol):
    """LangChain의 `BaseChatModel.ainvoke`가 훨씬 넓은 시그니처라서
    positional-only + `**kwargs`로 열어둬야 `ChatOpenAI`가 이걸 만족한다."""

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
        final = await self._graph.ainvoke({"transcript": transcript.to_markdown()})
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )

    def _build(self) -> Any:
        graph = StateGraph(_State)
        for key, instruction in (
            ("overview", OVERVIEW),
            ("action_items", ACTION_ITEMS),
            ("insights", INSIGHTS),
        ):
            graph.add_node(
                key,
                self._make_node(key, instruction),
                retry_policy=RETRY,
                timeout=NODE_TIMEOUT,
            )
            # START에서 세 노드로 각각 이으면 같은 super-step에서 동시에 돈다.
            # 노드를 체인으로 이으면 순차 실행이 된다.
            graph.add_edge(START, key)
            graph.add_edge(key, END)
        return graph.compile()

    def _make_node(self, key: str, instruction: str) -> Any:
        async def node(state: _State) -> dict[str, str]:
            prompt = CachedPrompt(prefix=state["transcript"], instruction=instruction)
            message = await self._model.ainvoke(prompt.render())
            return {key: str(message.content).strip()}

        node.__name__ = key
        return node
