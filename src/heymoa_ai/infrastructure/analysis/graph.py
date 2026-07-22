"""분석 그래프 — 항목을 동시에 만든다.

항목마다 노드 하나를 두고 START에서 각각 잇는다. 그러면 같은 super-step에서
동시에 실행된다. 노드를 체인으로 이으면 순차가 되어 시간이 항목 수만큼 늘어난다.

노드끼리 쓰는 state 키가 달라서 reducer가 필요 없다.
checkpointer를 달지 않는다 — 한 번 돌고 끝나는 실행이라 이어서 할 상태가 없다.
"""

from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.domain.entities.analysis import Transcript as DomainTranscript
from heymoa_ai.infrastructure.analysis.sections import SECTIONS, Section
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["LangGraphAnalyzer"]

RETRY = RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)
"""rate limit이나 일시적 네트워크 장애를 흡수한다.

LangGraph 기본 정책은 `RuntimeError`·`ValueError` 같은 것을 코드 버그로 보고
다시 시도하지 않는다. 같은 버그를 세 번 반복해봐야 결과가 같기 때문이다.
"""

NODE_TIMEOUT = 180.0


class ChatModel(Protocol):
    """LangChain의 `BaseChatModel`이 만족하는 최소 집합.

    `ainvoke`를 positional-only로 두고 `**kwargs`를 열어둔 이유는 LangChain 쪽
    시그니처가 훨씬 넓어서다. 좁게 적으면 `ChatOpenAI`가 이 Protocol을 만족하지 못한다.
    """

    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any: ...

    def with_structured_output(self, schema: Any, /, *args: Any, **kwargs: Any) -> Any: ...


class _State(TypedDict, total=False):
    transcript: str
    overview: str
    action_items: Any
    insights: Any


class LangGraphAnalyzer:
    def __init__(self, model: ChatModel) -> None:
        self._model = model
        self._graph = self._build()

    async def analyze(self, transcript: DomainTranscript) -> AnalysisResult:
        final = await self._graph.ainvoke({"transcript": transcript.to_markdown()})
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ()),
            insights=final.get("insights", ()),
        )

    def _build(self) -> Any:
        graph = StateGraph(_State)
        for section in SECTIONS:
            graph.add_node(
                section.key,
                self._make_node(section),
                retry_policy=RETRY,
                timeout=NODE_TIMEOUT,
            )
            graph.add_edge(START, section.key)
            graph.add_edge(section.key, END)
        return graph.compile()

    def _make_node(self, section: Section) -> Any:
        async def node(state: _State) -> dict[str, Any]:
            prompt = CachedPrompt(
                prefix=state["transcript"], instruction=section.instruction
            ).render()

            if section.schema is None:
                message = await self._model.ainvoke(prompt)
                return {section.key: str(message.content).strip()}

            structured = self._model.with_structured_output(section.schema)
            output = await structured.ainvoke(prompt)
            return {section.key: section.to_domain(output)}

        node.__name__ = section.key
        return node
