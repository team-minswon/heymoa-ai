"""분석이 첫 섹션까지 얼마나 걸렸나 (APP-199).

지금 남는 수치는 접수→완료 하나뿐입니다. 섹션 셋이 병렬이라 **첫 섹션은 훨씬 먼저
끝나는데** 그 시각을 아무 데서도 안 쟀습니다. APP-198이 부분 전송을 붙이면 그 값이 곧
유저가 화면에서 처음 뭔가를 보는 시각이 됩니다.
"""

import asyncio
import logging
from typing import Any

import pytest

from heymoa_ai.analysis.adapters.graph import LangGraphAnalyzer
from heymoa_ai.analysis.domain.entities import Transcript, TranscriptSegment
from heymoa_ai.platform.llm.graph_runtime import GraphRuntime

METRIC_LOGGER = "heymoa_ai.platform.observability.metrics"


def _metric_line(caplog: pytest.LogCaptureFixture) -> str:
    """`next()`를 쓰지 않습니다. 코루틴 안에서 StopIteration이 RuntimeError로 둔갑해
    "지표가 없다"는 사실이 실패 메시지에서 사라집니다."""
    lines = [r.getMessage() for r in caplog.records if "ttft=" in r.getMessage()]
    assert lines, (
        f"분석 지표 로그가 없습니다. 남은 로그: {[r.getMessage() for r in caplog.records]}"
    )
    return lines[-1]


TRANSCRIPT = Transcript(
    segments=(TranscriptSegment(text="배포 스크립트를 고치자", start_ms=0, end_ms=1200),),
    language="ko",
    participants=("민수",),
)


class _StaggeredModel:
    """섹션마다 다른 시간이 걸리는 모델입니다.

    셋이 같은 속도면 "첫 섹션"과 "전체 완료"가 구분되지 않아 검증이 무의미해집니다.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        await asyncio.sleep(0.05 * self.calls)
        return type("Reply", (), {"content": f"섹션 {self.calls}"})()


async def test_첫_섹션_완료가_전체_완료보다_먼저_기록된다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    await LangGraphAnalyzer(GraphRuntime(_StaggeredModel())).analyze(
        TRANSCRIPT, run_key="01JANALYSIS01"
    )

    line = _metric_line(caplog)
    assert "feature=analysis" in line
    assert "run_key=01JANALYSIS01" in line
    assert "ttft=없음" not in line, "첫 섹션이 끝났는데 기록되지 않았습니다"


async def test_분석이_실패해도_지표가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """실패한 분석이야말로 얼마나 돌다 죽었는지가 궁금합니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)

    class _Broken:
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("provider가 끊겼습니다")

    with pytest.raises(Exception, match="provider가 끊겼습니다"):
        await LangGraphAnalyzer(GraphRuntime(_Broken())).analyze(
            TRANSCRIPT, run_key="01JANALYSIS02"
        )

    line = _metric_line(caplog)
    assert "outcome=error" in line
    assert "ttft=없음" in line, "한 섹션도 못 만들었으면 첫 산출물이 없습니다"
