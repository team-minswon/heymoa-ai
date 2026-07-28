"""임베딩 실패가 분석을 죽이지 않는가.

**이 파일이 이 이슈에서 가장 값이 나가는 검사입니다.** 요약이 본체고 임베딩은 부산물인데,
노드가 예외를 올리면 그래프 전체가 터지고 `RunAnalysis`가 `FAILED` callback을 쏩니다 —
회의 요약이 임베딩 때문에 통째로 날아갑니다.
"""

import asyncio
from typing import Any

from langchain_core.messages import AIMessage

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis import graph as graph_module
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.graph_runtime import GraphRuntime

TRANSCRIPT = Transcript(
    segments=(TranscriptSegment(text="배포 스크립트를 고칩시다", start_ms=0, end_ms=1000),)
)


class _Model:
    """섹션 셋에 같은 답을 돌려줍니다. 어느 노드가 불렀는지는 여기서 안 봅니다."""

    async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> AIMessage:
        return AIMessage(content="요약입니다")


class _Recording:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def embed(self, note_id: str, segments: tuple[TranscriptSegment, ...]) -> int:
        self.calls.append((note_id, len(segments)))
        return len(segments)


class _Broken:
    async def embed(self, note_id: str, segments: tuple[TranscriptSegment, ...]) -> int:
        raise RuntimeError("pgvector가 죽었습니다")


async def test_임베딩이_터져도_요약은_돌아온다() -> None:
    analyzer = LangGraphAnalyzer(GraphRuntime(_Model()), _Broken())

    result = await analyzer.analyze(TRANSCRIPT, run_key="0ANALYSIS0001", note_id="0NOTE00000001")

    assert result.overview == "요약입니다"
    assert result.action_items == "요약입니다"
    assert result.insights == "요약입니다"


async def test_임베딩은_analysis_id가_아니라_note_id를_받는다() -> None:
    """재분석하면 `analysis_id`는 바뀌고 `note_id`는 그대로입니다.

    `run_key`로 지우면 재분석마다 행이 쌓입니다. 여기가 그 배선을 지키는 자리입니다.
    """
    embedder = _Recording()
    analyzer = LangGraphAnalyzer(GraphRuntime(_Model()), embedder)

    await analyzer.analyze(TRANSCRIPT, run_key="0ANALYSIS0001", note_id="0NOTE00000001")

    assert embedder.calls == [("0NOTE00000001", 1)]


async def test_note_id가_없으면_임베딩을_건너뛴다() -> None:
    """`note_id` 없이 부르는 경로(eval 등)에서 빈 키로 행을 쌓으면 안 됩니다."""
    embedder = _Recording()
    analyzer = LangGraphAnalyzer(GraphRuntime(_Model()), embedder)

    await analyzer.analyze(TRANSCRIPT, run_key="0ANALYSIS0001")

    assert embedder.calls == []


async def test_임베더가_없어도_그래프가_돈다() -> None:
    """임베딩을 안 붙인 구성에서도 그래프 모양이 같아야 합니다."""
    result = await LangGraphAnalyzer(GraphRuntime(_Model())).analyze(
        TRANSCRIPT, run_key="0ANALYSIS0001"
    )

    assert result.overview == "요약입니다"


async def test_임베딩이_느려도_요약은_돌아온다(monkeypatch: Any) -> None:
    """**`add_node(timeout=)`을 쓰면 여기서 깨집니다.**

    그건 예외를 노드 **밖에서** 올려서 노드 안의 `except`가 못 봅니다. 그러면
    `AnalysisTimeoutError`가 되어 `TIMEOUT` callback으로 나가고, server는 재시도할
    가치가 있다고 읽어 **이미 돈을 다 쓴 요약을 버리고 처음부터 다시 돌립니다.**
    """

    class _Slow:
        async def embed(self, note_id: str, segments: tuple[TranscriptSegment, ...]) -> int:
            await asyncio.sleep(5)
            return 0

    monkeypatch.setattr(graph_module, "EMBED_TIMEOUT", 0.05)
    analyzer = LangGraphAnalyzer(GraphRuntime(_Model()), _Slow())

    result = await analyzer.analyze(TRANSCRIPT, run_key="0ANALYSIS0001", note_id="0NOTE00000001")

    assert result.overview == "요약입니다"
