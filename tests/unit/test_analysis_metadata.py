"""Langfuse에서 trace를 찾으려면 실행에 도메인 키와 이름 규칙이 실려야 합니다."""

from typing import Any

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer

TRANSCRIPT = Transcript(
    segments=(
        TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),
    ),
    language="ko",
    participants=("민수",),
)


class SpyGraph:
    def __init__(self) -> None:
        self.config: dict[str, Any] | None = None

    async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, str]:
        self.config = config
        return {"overview": "개요", "action_items": "- 할 일", "insights": "- 인사이트"}


class StubModel:
    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("가짜 그래프를 쓰므로 모델은 불리지 않습니다")


async def test_실행에_feature와_run_key가_실린다() -> None:
    analyzer = LangGraphAnalyzer(StubModel())
    spy = SpyGraph()
    analyzer._graph = spy  # noqa: SLF001 — 넘어가는 config를 보는 게 이 테스트의 전부입니다

    await analyzer.analyze(TRANSCRIPT, run_key="01JABCDEFGHIJ")

    assert spy.config is not None
    assert spy.config["run_name"] == "analyze-transcript"
    assert spy.config["metadata"] == {
        "feature": "analysis",
        "run_key": "01JABCDEFGHIJ",
        "langfuse_tags": ["analysis"],
    }
