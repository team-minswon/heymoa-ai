"""분석 실행 하나가 무엇을 남기고 무엇을 던지나.

**부분 성공을 내보내지 않습니다.** 섹션 하나라도 못 채우면 던지고, 타임아웃과 그 밖을
갈라서 던집니다 — server가 재시도할 가치를 그것으로 판단합니다.

지표는 `TurnMetrics`가 재고 그 자체는 관측 테스트가 봅니다. 여기서는 **이 실행이 지표에
닿는가**만 봅니다.
"""

import logging
from typing import Any

import pytest

from heymoa.application.policies.sections import AnalysisPolicy, SectionPolicy
from heymoa.domain.entities.ledger import CandidateLedger, LedgerCandidate
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.observability import ANALYSIS
from tests.doubles.models import Structured, reply
from tests.doubles.ports import Prompts
from tests.factories.policies import SECTION_KEYS, analysis_policy, limits
from tests.factories.transcripts import transcript

TRANSCRIPT = transcript()

USAGE = {"input_tokens": 100, "input_token_details": {"cache_read": 40}}


class _Model(Structured):
    def __init__(self, key: str, error: BaseException | None, seen: list[Any]) -> None:
        self._key = key
        self._error = error
        self._seen = seen

    async def ainvoke(self, messages: object, config: Any = None) -> dict[str, Any]:
        self._seen.append(config)
        if self._error is not None:
            raise self._error
        return reply(f"{self._key} 결과", usage=USAGE, response_id=f"gen-{self._key}")


class _Registry:
    def __init__(self, error: BaseException | None, seen: list[Any]) -> None:
        self._error = error
        self.seen = seen

    def chat_model(self, spec: SectionPolicy) -> _Model:
        return _Model(spec.key, self._error, self.seen)


class _Handler:
    """Langfuse 콜백 자리입니다. 실행이 끝나면 지표가 여기서 trace id를 되받습니다."""

    def __init__(self) -> None:
        self.last_trace_id = "trace-abc"


def _analyzer(
    error: BaseException | None = None,
    *,
    linked: object | None = None,
    callbacks: list[Any] | None = None,
) -> tuple[LangGraphAnalyzer, _Registry]:
    registry = _Registry(error, [])
    analyzer = LangGraphAnalyzer(
        analysis_policy(retry=0),
        registry,  # type: ignore[arg-type]
        Prompts(linked=linked),
        (lambda: list(callbacks)) if callbacks is not None else list,
    )
    return analyzer, registry


async def test_섹션을_전부_채워_돌려준다() -> None:
    analyzer, _ = _analyzer()

    result = await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert sorted(result.sections) == sorted(SECTION_KEYS)


async def test_원장이_있어도_섹션마다_model을_한_번만_부른다() -> None:
    """전환용 A/B가 제품 요청마다 모델 비용을 두 배로 만들면 안 됩니다."""
    analyzer, registry = _analyzer()
    ledger = CandidateLedger(
        candidates=(
            LedgerCandidate(
                candidate_id="01JCAND000001",
                revision=1,
                kind=CandidateKind.DECISION,
                status=CandidateStatus.OPEN,
                close_reason=None,
                content="후보 결정",
            ),
        )
    )

    await analyzer.analyze(TRANSCRIPT, ledger=ledger, run_key="r-1")

    assert len(registry.seen) == len(SECTION_KEYS)
    assert all(config["metadata"]["run_key"] == "r-1" for config in registry.seen)


async def test_타임아웃은_타임아웃인_채로_올라간다() -> None:
    """**server가 재시도할 가치를 이것으로 판단합니다.** 일반 실패로 뭉개면 안 됩니다."""
    analyzer, _ = _analyzer(TimeoutError("느립니다"))

    with pytest.raises(AnalysisTimeoutError):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")


async def test_그_밖의_실패는_분석_실패다() -> None:
    analyzer, _ = _analyzer(RuntimeError("provider가 죽었습니다"))

    with pytest.raises(AnalysisFailedError) as caught:
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert not isinstance(caught.value, AnalysisTimeoutError)


async def test_섹션마다_trace_메타데이터가_실린다() -> None:
    """**어느 섹션이 몇 번째 시도인지 안 보이면 재시도를 조절할 근거가 없습니다.**"""
    analyzer, registry = _analyzer()

    await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert all(config["metadata"]["run_key"] == "r-1" for config in registry.seen)


async def test_섹션_이름이_trace_태그로_나간다() -> None:
    """Langfuse에서 이 태그로 갈라 봅니다."""
    analyzer, registry = _analyzer()

    await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert {config["tags"][0] for config in registry.seen} == {
        f"section:{key}" for key in SECTION_KEYS
    }


async def test_첫_시도는_attempt가_1이다() -> None:
    analyzer, registry = _analyzer()

    await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert all(config["metadata"]["attempt"] == 1 for config in registry.seen)


async def test_실행_지표가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """부르는 쪽이 마무리를 들고 있으면 새로 재는 자리가 생길 때 빠뜨립니다."""
    analyzer, _ = _analyzer()

    with caplog.at_level(logging.INFO):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert any(f"feature={ANALYSIS}" in record.getMessage() for record in caplog.records)


async def test_실패해도_지표가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """실패한 실행이 지표에서 빠지면 성공률이 항상 100%입니다."""
    analyzer, _ = _analyzer(RuntimeError("죽었습니다"))

    with caplog.at_level(logging.INFO), pytest.raises(AnalysisFailedError):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert any("outcome=error" in record.getMessage() for record in caplog.records)


async def test_첫_산출물_시각이_전체보다_이르다(caplog: pytest.LogCaptureFixture) -> None:
    """**분석의 첫 산출물은 첫 섹션 완료입니다.** 셋이 같이 도니 가장 빠른 것이 여기를 지납니다."""
    analyzer, _ = _analyzer()

    with caplog.at_level(logging.INFO):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    line = next(r.getMessage() for r in caplog.records if "실행 지표" in r.getMessage())
    first = int(line.split("first_token_ms=")[1].split()[0])
    total = int(line.split("total_ms=")[1].split()[0])

    assert first <= total


async def test_재시도한_섹션이_있으면_경고를_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """안 남기면 조용히 예산을 넘깁니다."""
    policy = AnalysisPolicy(
        limits=limits(),
        sections=(SectionPolicy(key="overview", prompt="p", model="test/m", instruction="i"),),
    )
    seen: list[Any] = []
    analyzer = LangGraphAnalyzer(
        policy,
        _Registry(TimeoutError("느립니다"), seen),  # type: ignore[arg-type]
        Prompts(),
    )

    with caplog.at_level(logging.INFO), pytest.raises(AnalysisTimeoutError):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    assert any("재시도한 섹션" in record.getMessage() for record in caplog.records)


async def test_섹션마다의_게이트웨이_호출_id가_한_줄에_모인다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """섹션 셋이 각각 호출입니다. 하나라도 빠지면 그 실행의 비용을 다 못 셉니다."""
    analyzer, _ = _analyzer()

    with caplog.at_level(logging.INFO):
        await analyzer.analyze(TRANSCRIPT, run_key="r-1")

    line = next(r.getMessage() for r in caplog.records if "실행 지표" in r.getMessage())
    ids = line.split("provider_request_ids=")[1].split()[0]

    assert sorted(ids.split(",")) == sorted(f"gen-{key}" for key in SECTION_KEYS)
