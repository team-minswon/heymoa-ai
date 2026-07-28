"""Langfuse에서 trace를 찾으려면 실행에 도메인 키와 이름 규칙이 실려야 합니다."""

from collections.abc import AsyncIterator
from typing import Any, cast

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.graph_runtime import GraphRuntime
from heymoa_ai.infrastructure.prompts import ResolvedPrompt

TRANSCRIPT = Transcript(
    segments=(
        TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),
    ),
    language="ko",
    participants=("민수",),
)


class SpyGraph:
    """`astream(updates)`를 흉내 냅니다.

    분석이 `ainvoke`에서 `astream`으로 바뀌었습니다(APP-199) — 섹션 셋이 병렬이라
    첫 섹션 완료 시각을 알려면 노드가 끝나는 대로 받아야 합니다. `updates`는 노드
    이름을 키로 감싼 dict를 흘리므로 그 모양 그대로 냅니다.
    """

    def __init__(self) -> None:
        self.config: dict[str, Any] | None = None

    async def astream(
        self, state: dict[str, Any], config: Any = None, **kwargs: Any
    ) -> AsyncIterator[dict[str, dict[str, str]]]:
        self.config = config
        yield {"generate-overview": {"overview": "개요"}}
        yield {"generate-action-items": {"action_items": "- 할 일"}}
        yield {"generate-insights": {"insights": "- 인사이트"}}


class StubModel:
    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("가짜 그래프를 쓰므로 모델은 불리지 않습니다")


async def test_실행에_feature와_run_key가_실린다() -> None:
    analyzer = LangGraphAnalyzer(GraphRuntime(StubModel()))
    spy = SpyGraph()
    # 스파이는 `astream`만 구현합니다. 컴파일된 그래프 자리에 끼우는 테스트 전용 주입입니다.
    analyzer._graph = cast(Any, spy)  # noqa: SLF001 — 넘어가는 config를 보는 게 이 테스트의 전부입니다

    await analyzer.analyze(TRANSCRIPT, run_key="01JABCDEFGHIJ")

    assert spy.config is not None
    assert spy.config["run_name"] == "analyze-transcript"
    assert spy.config["metadata"] == {
        "feature": "analysis",
        "run_key": "01JABCDEFGHIJ",
        "langfuse_tags": ["analysis"],
    }


class _StubPrompts:
    """정해진 결과만 돌려주는 프롬프트 소스입니다. Langfuse를 안 탑니다."""

    def __init__(self, langfuse_prompt: object | None) -> None:
        self._langfuse_prompt = langfuse_prompt

    def resolve(self, name: str, fallback: str) -> ResolvedPrompt:
        return ResolvedPrompt(fallback, self._langfuse_prompt)


class _Probe(BaseCallbackHandler):
    def __init__(self) -> None:
        self.metadatas: list[dict[str, Any]] = []

    def on_chain_start(
        self, serialized: Any, inputs: Any, *, metadata: Any = None, **kwargs: Any
    ) -> None:
        if metadata:
            self.metadatas.append(metadata)


async def test_langfuse_prompt가_있으면_노드가_template_metadata로_실어_보낸다() -> None:
    sentinel = object()
    # 링크 경로는 실제 Runnable을 씁니다 — 세 섹션이 세 번 부르니 답도 셋.
    model = GenericFakeChatModel(
        messages=iter([AIMessage("개요"), AIMessage("- 할 일"), AIMessage("- 인사이트")])
    )
    probe = _Probe()

    await LangGraphAnalyzer(
        GraphRuntime(model, prompts=_StubPrompts(sentinel), callback_factory=lambda: [probe])
    ).analyze(TRANSCRIPT, run_key="t")

    linked = [m for m in probe.metadatas if m.get("langfuse_prompt") is sentinel]
    assert linked, "노드가 langfuse_prompt를 metadata로 싣지 않았습니다"
