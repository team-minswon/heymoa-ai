"""그래프가 세 항목을 병렬로 만드는가. 모델이 가짜라 과금되지 않는다."""

import asyncio

import pytest

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer

TRANSCRIPT = Transcript(
    segments=(
        TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),
    ),
    language="ko",
    participants=("민수",),
)


class RateLimitedError(Exception):
    """provider의 일시적 장애를 흉내낸다.

    RuntimeError를 쓰면 안 된다 — LangGraph의 default_retry_on이 그건 프로그래밍
    오류로 보고 재시도하지 않는다. openai.RateLimitError는 그 목록에 없어서 재시도된다.
    """


class FakeModel:
    """지시문에 든 항목명으로 어느 노드인지 구분해서 다른 답을 준다."""

    def __init__(self, delay: float = 0.0, fail_on: str | None = None) -> None:
        self.delay = delay
        self.fail_on = fail_on
        self.calls: list[str] = []
        self.attempts = 0

    async def ainvoke(self, prompt: str) -> object:
        self.attempts += 1
        await asyncio.sleep(self.delay)
        for tag in ("개요", "할 일", "인사이트"):
            if f"**{tag}**" in prompt:
                self.calls.append(tag)
                if self.fail_on == tag:
                    raise RateLimitedError("429")
                return type("Msg", (), {"content": f"# {tag}"})()
        raise AssertionError(f"알 수 없는 프롬프트: {prompt[-80:]}")


async def test_세_항목이_전부_채워진다() -> None:
    result = await LangGraphAnalyzer(FakeModel()).analyze(TRANSCRIPT)

    assert result.overview == "# 개요"
    assert result.action_items == "# 할 일"
    assert result.insights == "# 인사이트"


async def test_세_노드가_동시에_돈다() -> None:
    model = FakeModel(delay=0.2)

    loop = asyncio.get_running_loop()
    started = loop.time()
    await LangGraphAnalyzer(model).analyze(TRANSCRIPT)
    elapsed = loop.time() - started

    assert len(model.calls) == 3
    assert elapsed < 0.5, f"순차로 돌면 0.6초를 넘는다 (실제 {elapsed:.2f}s)"


async def test_일시적_실패는_그_노드만_재시도한다() -> None:
    model = FakeModel(fail_on="인사이트")

    with pytest.raises(RateLimitedError):
        await LangGraphAnalyzer(model).analyze(TRANSCRIPT)

    assert model.calls.count("인사이트") == 3, "max_attempts만큼 다시 시도한다"
    assert model.calls.count("개요") == 1, "성공한 노드는 다시 안 돈다"


async def test_프로그래밍_오류는_재시도하지_않는다() -> None:
    """LangGraph의 default_retry_on이 RuntimeError·ValueError 같은 건 걸러낸다.
    코드 버그를 세 번 반복해봐야 같은 결과다."""

    class Buggy(FakeModel):
        insight_calls = 0

        async def ainvoke(self, prompt: str) -> object:
            if "**인사이트**" in prompt:
                self.insight_calls += 1
                raise RuntimeError("코드 버그")
            return await super().ainvoke(prompt)

    buggy = Buggy()
    with pytest.raises(RuntimeError):
        await LangGraphAnalyzer(buggy).analyze(TRANSCRIPT)

    assert buggy.insight_calls == 1
