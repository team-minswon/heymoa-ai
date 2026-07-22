"""그래프가 항목을 동시에 만드는가. 모델이 가짜라 과금되지 않는다."""

import asyncio
from typing import Any

import pytest

from heymoa_ai.domain.entities.analysis import ActionItem, Insight, Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.analysis.sections import ActionItemsOut, InsightsOut

TRANSCRIPT = Transcript(
    segments=(
        TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),
    ),
    language="ko",
    participants=("민수",),
)


class RateLimitedError(Exception):
    """provider의 일시적 장애를 흉내낸다.

    `RuntimeError`를 쓰면 안 된다 — LangGraph 기본 정책이 그걸 코드 버그로 보고
    다시 시도하지 않는다. `openai.RateLimitError`는 그 목록에 없어서 재시도된다.
    """


class _Structured:
    """`with_structured_output`이 돌려주는 래퍼. 스키마에 맞는 인스턴스를 만들어 준다."""

    def __init__(self, model: "FakeModel", schema: type[Any]) -> None:
        self._model = model
        self._schema = schema

    async def ainvoke(self, prompt: str, /, *args: Any, **kwargs: Any) -> Any:
        await self._model.record(prompt)
        if self._schema is ActionItemsOut:
            return ActionItemsOut.model_validate(
                {"items": [{"content": "배포 스크립트 수정", "assignee": "민수"}]}
            )
        return InsightsOut.model_validate({"items": [{"content": "배포가 수동이다"}]})


class FakeModel:
    """지시문의 첫 단어로 어느 항목인지 구분한다."""

    def __init__(self, delay: float = 0.0, fail_on: str | None = None) -> None:
        self.delay = delay
        self.fail_on = fail_on
        self.calls: list[str] = []

    def _label(self, prompt: str) -> str:
        for label, marker in (
            ("overview", "무엇을 다뤘고"),
            ("action_items", "실행 항목을"),
            ("insights", "다시 볼 가치가"),
        ):
            if marker in prompt:
                return label
        raise AssertionError(f"알 수 없는 프롬프트: {prompt[-80:]}")

    async def record(self, prompt: str) -> str:
        label = self._label(prompt)
        self.calls.append(label)
        await asyncio.sleep(self.delay)
        if self.fail_on == label:
            raise RateLimitedError("429")
        return label

    async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
        await self.record(str(prompt))
        return type("Msg", (), {"content": "이번 회의는 배포 개선을 다뤘다."})()

    def with_structured_output(self, schema: Any, /, *args: Any, **kwargs: Any) -> Any:
        return _Structured(self, schema)


async def test_개요는_텍스트고_나머지는_구조로_온다() -> None:
    result = await LangGraphAnalyzer(FakeModel()).analyze(TRANSCRIPT)

    assert result.overview == "이번 회의는 배포 개선을 다뤘다."
    assert result.action_items == (ActionItem(content="배포 스크립트 수정", assignee="민수"),)
    assert result.insights == (Insight(content="배포가 수동이다"),)


async def test_세_노드가_동시에_돈다() -> None:
    model = FakeModel(delay=0.2)

    loop = asyncio.get_running_loop()
    started = loop.time()
    await LangGraphAnalyzer(model).analyze(TRANSCRIPT)
    elapsed = loop.time() - started

    assert len(model.calls) == 3
    assert elapsed < 0.5, f"순차로 돌면 0.6초를 넘는다 (실제 {elapsed:.2f}s)"


async def test_일시적_실패는_그_항목만_다시_시도한다() -> None:
    model = FakeModel(fail_on="insights")

    with pytest.raises(RateLimitedError):
        await LangGraphAnalyzer(model).analyze(TRANSCRIPT)

    assert model.calls.count("insights") == 3, "max_attempts만큼 다시 시도한다"
    assert model.calls.count("overview") == 1, "성공한 항목은 다시 안 돈다"


async def test_코드_버그는_다시_시도하지_않는다() -> None:
    """같은 버그를 세 번 반복해봐야 결과가 같다. LangGraph 기본 정책이 걸러낸다."""

    class Buggy(FakeModel):
        insight_calls = 0

        def with_structured_output(self, schema: Any, /, *args: Any, **kwargs: Any) -> Any:
            if schema is InsightsOut:
                buggy = self

                class Boom:
                    async def ainvoke(self, prompt: str, /, *a: Any, **kw: Any) -> Any:
                        buggy.insight_calls += 1
                        raise ValueError("코드 버그")

                return Boom()
            return super().with_structured_output(schema)

    model = Buggy()
    with pytest.raises(ValueError, match="코드 버그"):
        await LangGraphAnalyzer(model).analyze(TRANSCRIPT)

    assert model.insight_calls == 1
