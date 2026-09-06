"""그래프가 항목을 동시에 만드는가. 모델이 가짜라 과금되지 않습니다."""

import asyncio
from typing import Any

import httpx
import openai
import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.sections import AnalysisPolicy
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import _FixedRegistry
from tests.doubles.models import Structured, reply
from tests.doubles.ports import Prompts

TRANSCRIPT = Transcript(
    segments=(
        TranscriptSegment(
            segment_id=parse_tsid("01JSEG0000000"),
            text="배포 스크립트 고치자",
            start_ms=0,
            end_ms=1200,
            speaker="민수",
        ),
    ),
    language="ko",
    participants=("민수",),
)

ANSWERS = {
    "overview": "이번 회의는 배포 개선을 다뤘다.",
    "action_items": "민수: 배포 스크립트 수정",
    "decisions": "배포 자동화를 다음 스프린트에 넣기로 정했다",
}

MARKERS = (
    ("overview", "무엇을 다뤘고"),
    ("action_items", "실행 항목을"),
    ("decisions", "정해진 것을"),
)
"""**진짜 지시문의 조각입니다.** `sections.yml`을 고치면 여기가 먼저 빨개져서,
어느 섹션이 도는지 대역이 못 가리게 되는 것을 알려 줍니다."""


POLICY = load_policies().analysis
"""**진짜 `sections.yml`입니다.** 예산과 재시도가 코드가 아니라 여기 있어서,
값을 테스트에 베껴 적으면 yml을 고칠 때 조용히 갈라집니다."""

ATTEMPTS = POLICY.limits.retry + 1
"""첫 시도를 포함한 횟수입니다. `retry`는 다시 하는 횟수만 셉니다."""


def _analyzer(model: Any, policy: AnalysisPolicy | None = None) -> LangGraphAnalyzer:
    """정책은 진짜, 모델만 가짜입니다. 배선이 검증돼야 하는 자리라 그래프를 실제로 씁니다."""
    return LangGraphAnalyzer(policy or POLICY, _FixedRegistry(model), Prompts())


def _rate_limited() -> openai.RateLimitError:
    """게이트웨이가 내는 429입니다. 우리 재시도 판정이 아는 타입이라야 다시 돕니다."""
    request = httpx.Request("POST", "http://gateway/v1/chat")
    return openai.RateLimitError("429", response=httpx.Response(429, request=request), body=None)


class FakeModel(Structured):
    def __init__(self, delay: float = 0.0, fail_on: str | None = None) -> None:
        self.delay = delay
        self.fail_on = fail_on
        self.calls: list[str] = []

    def _label(self, prompt: str) -> str:
        for label, marker in MARKERS:
            if marker in prompt:
                return label
        raise AssertionError(f"알 수 없는 프롬프트: {prompt[-80:]}")

    async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
        label = self._label(str(prompt))
        self.calls.append(label)
        await asyncio.sleep(self.delay)
        if self.fail_on == label:
            raise _rate_limited()
        return reply(ANSWERS[label], evidence=[1])


async def test_세_항목이_전부_채워진다() -> None:
    result = await _analyzer(FakeModel()).analyze(TRANSCRIPT, run_key="test")

    assert {key: items[0].content for key, items in result.sections.items()} == ANSWERS


async def test_모델이_답한_줄_번호가_세그먼트_id가_된다() -> None:
    """**여기가 근거의 배선입니다.** 전사 렌더가 낸 표를 노드가 못 받으면 근거가 통째로
    비고, 그 실패는 조용합니다 — 항목은 그대로 나갑니다."""
    result = await _analyzer(FakeModel()).analyze(TRANSCRIPT, run_key="test")

    assert result.sections["overview"][0].evidence == ("01JSEG0000000",)


async def test_세_노드가_동시에_돈다() -> None:
    model = FakeModel(delay=0.2)

    loop = asyncio.get_running_loop()
    started = loop.time()
    await _analyzer(model).analyze(TRANSCRIPT, run_key="test")
    elapsed = loop.time() - started

    assert len(model.calls) == len(POLICY.sections)
    assert elapsed < 0.5, f"순차로 돌면 0.6초를 넘는다 (실제 {elapsed:.2f}s)"


async def test_일시적_실패는_그_항목만_다시_시도한다() -> None:
    model = FakeModel(fail_on="decisions")

    with pytest.raises(AnalysisFailedError):
        await _analyzer(model).analyze(TRANSCRIPT, run_key="test")

    assert model.calls.count("decisions") == ATTEMPTS, "정책이 정한 횟수만큼 다시 시도한다"
    assert model.calls.count("overview") == 1, "성공한 항목은 다시 안 돈다"


async def test_코드_버그는_다시_시도하지_않는다() -> None:
    class Buggy(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            if "정해진 것을" in str(prompt):
                self.calls.append("decisions")
                raise ValueError("코드 버그")
            return await super().ainvoke(prompt)

    model = Buggy()
    with pytest.raises(AnalysisFailedError, match="코드 버그"):
        await _analyzer(model).analyze(TRANSCRIPT, run_key="test")

    assert model.calls.count("decisions") == 1


async def test_provider_타임아웃은_AnalysisTimeoutError으로_올라온다() -> None:
    """openai.APITimeoutError는 TimeoutError 하위가 아닙니다. 놓치면 TIMEOUT 코드가 안 나갑니다."""

    class TimingOut(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            raise openai.APITimeoutError(request=httpx.Request("POST", "http://x"))

    with pytest.raises(AnalysisTimeoutError):
        await _analyzer(TimingOut()).analyze(TRANSCRIPT, run_key="test")


async def test_노드_제한_시간이_실제로_발동해도_AnalysisTimeoutError다() -> None:
    """LangGraph는 NodeTimeoutError를 던집니다. 그것도 TimeoutError 하위가 아닙니다.

    모델이 TimeoutError를 직접 던지게 하면 이 경로를 지나지 않아서 못 잡습니다.
    """

    class Slow(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(5)
            return await super().ainvoke(prompt)

    # 상한은 정책이 갖습니다. 테스트가 5초를 기다릴 수는 없으니 그 값만 줄입니다.
    quick = POLICY.model_copy(
        update={"limits": POLICY.limits.model_copy(update={"timeout_seconds": 0.05})}
    )

    with pytest.raises(AnalysisTimeoutError):
        await _analyzer(Slow(), quick).analyze(TRANSCRIPT, run_key="test")


async def test_사유_없는_타임아웃도_사유를_싣는다() -> None:
    """사유가 빈 예외로 잘려도 실패에 사유가 실립니다."""

    class Slow(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(5)
            return await super().ainvoke(prompt)

    quick = POLICY.model_copy(
        update={"limits": POLICY.limits.model_copy(update={"timeout_seconds": 0.05})}
    )

    with pytest.raises(AnalysisTimeoutError) as caught:
        await _analyzer(Slow(), quick).analyze(TRANSCRIPT, run_key="test")
    assert str(caught.value)


async def test_한_섹션만_자기_예산에_잘려도_AnalysisTimeoutError다() -> None:
    """decisions만 잘리고 나머지 둘은 끝나는, 프로덕션에서 실제로 나는 모양입니다.

    나머지가 채워진 채로 끊기면 `_complete`가 먼저 걸려 `LLM_PROVIDER_ERROR`로 나갈
    수도 있는 자리입니다. 그러면 server가 재시도할 가치를 잘못 판단합니다.
    """

    class SlowDecisions(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            if "정해진 것을" in str(prompt):
                self.calls.append("decisions")
                await asyncio.sleep(5)
            return await super().ainvoke(prompt)

    # 섹션 하나에만 예산을 답니다. `sections.yml`의 decisions가 60을 갖는 것과 같은 모양입니다.
    cut = POLICY.model_copy(
        update={
            "sections": tuple(
                section.model_copy(update={"timeout_seconds": 0.05})
                if section.key == "decisions"
                else section
                for section in POLICY.sections
            )
        }
    )

    with pytest.raises(AnalysisTimeoutError):
        await _analyzer(SlowDecisions(), cut).analyze(TRANSCRIPT, run_key="test")


async def test_asyncio_타임아웃도_AnalysisTimeoutError다() -> None:
    class TimingOut(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            raise TimeoutError("180s")

    with pytest.raises(AnalysisTimeoutError):
        await _analyzer(TimingOut()).analyze(TRANSCRIPT, run_key="test")


async def test_원인_체인에_숨은_타임아웃도_잡는다() -> None:
    """LangChain이 원인을 감싸서 올려보내는 경우가 있습니다."""

    class Wrapped(FakeModel):
        async def ainvoke(self, prompt: Any, /, *args: Any, **kwargs: Any) -> Any:
            try:
                raise openai.APITimeoutError(request=httpx.Request("POST", "http://x"))
            except openai.APITimeoutError as exc:
                raise RuntimeError("호출 실패") from exc

    with pytest.raises(AnalysisTimeoutError):
        await _analyzer(Wrapped()).analyze(TRANSCRIPT, run_key="test")


async def test_타임아웃이_아닌_실패는_AnalysisError다() -> None:
    model = FakeModel(fail_on="decisions")

    with pytest.raises(AnalysisFailedError) as caught:
        await _analyzer(model).analyze(TRANSCRIPT, run_key="test")

    assert not isinstance(caught.value, AnalysisTimeoutError)
