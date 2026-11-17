"""정밀 판정 노드: 추출 → 판정 두 단계. 판정이 실패해도 추출 결과가 섭니다."""

import asyncio
from typing import Any, cast

import pytest
from langchain_core.language_models import BaseChatModel
from pydantic import ValidationError

from heymoa.application.policies.classification import ClassificationPolicy, PrecisionJudgeSpec
from heymoa.application.services.live.precision import (
    PrecisionJudgement,
    PrecisionOutcome,
    PrecisionVerdict,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.live.classifier import LiveContextClassifier
from heymoa.infrastructure.agent.live.model_io.precision_output import parse_precision_output
from heymoa.infrastructure.agent.live.precision import ModelPrecisionJudge
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from tests.doubles.ports import SnapshotShortlistIndex
from tests.factories.policies import LANE
from tests.unit.application.live.dispatch.data import PAYLOAD, RUN, FakeApplyRequestWriter, _RunKeys
from tests.unit.application.live.dispatch.fakes import _service
from tests.unit.infrastructure.agent.live.test_classifier import (
    PHRASES,
    SPEC,
    CapturingModel,
    RecordingModelObserver,
    WordCodec,
    _create,
    _output,
    _snapshot,
)

PRECISION = PrecisionJudgeSpec(
    model="test/model-v1",
    prompt="live/precision",
    enabled=True,
    timeout_seconds=1,
    output_token_limit=256,
    max_items=8,
    judged_kinds=frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM, ProposalKind.ISSUE}),
)
PROMPTS = StaticPrompts({"live/context": "system prompt", "live/precision": "판정 기준"})


class SlowModel(CapturingModel):
    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        await asyncio.sleep(5)
        raise AssertionError("상한에서 끊겨야 합니다")


class PrecisionObserver(RecordingModelObserver):
    def __init__(self) -> None:
        super().__init__()
        self.judged_calls: list[dict[str, object]] = []

    def judged(self, **values: object) -> None:
        self.judged_calls.append(values)


def _verdicts(*items: dict[str, object]) -> dict[str, object]:
    return {"verdicts": list(items)}


def _classifier(
    judge_model: CapturingModel | None,
    observer: RecordingModelObserver | None = None,
    spec: PrecisionJudgeSpec = PRECISION,
    creates: tuple[dict[str, Any], ...] = (_create(),),
    extractor: CapturingModel | None = None,
) -> LiveContextClassifier:
    extractor = extractor or CapturingModel(_output(creates=list(creates)))
    return LiveContextClassifier(
        cast(BaseChatModel, extractor),
        SPEC,
        PROMPTS,
        WordCodec(),
        ClassificationPolicy(max_window_tokens=300),
        phrases=PHRASES,
        index=SnapshotShortlistIndex(_snapshot().proposals),
        model_observer=cast(Any, observer),
        precision=None
        if judge_model is None
        else ModelPrecisionJudge(cast(BaseChatModel, judge_model), spec, PROMPTS, PHRASES),
    )


# --- 출력 해석 -----------------------------------------------------------


def test_틀린_항목만_버립니다() -> None:
    body = _verdicts(
        {"item": 1, "verdict": "DROP", "kind": None},
        {"item": 2, "verdict": "MAYBE", "kind": None},
    )

    assert parse_precision_output(body) == {1: PrecisionJudgement(PrecisionVerdict.DROP)}


def test_같은_항목의_판정이_둘이면_첫_판정을_씁니다() -> None:
    body = _verdicts(
        {"item": 1, "verdict": "KEEP", "kind": None},
        {"item": 1, "verdict": "DROP", "kind": None},
    )

    assert parse_precision_output(body)[1].verdict is PrecisionVerdict.KEEP


def test_종류_변경은_새_종류를_읽습니다() -> None:
    body = _verdicts({"item": 1, "verdict": "RECLASSIFY", "kind": "ACTION_ITEM"})

    assert parse_precision_output(body)[1].kind is ProposalKind.ACTION_ITEM


# --- 그래프 --------------------------------------------------------------


@pytest.mark.asyncio
async def test_버림_판정이_결과에_반영됩니다() -> None:
    judge = CapturingModel(_verdicts({"item": 1, "verdict": "DROP", "kind": None}))

    result = await _classifier(judge).classify(_snapshot(), run_key="attempt_1")

    assert result.changes == ()


@pytest.mark.asyncio
async def test_판정_호출이_실패하면_추출_결과를_씁니다() -> None:
    judge = CapturingModel(error=ValueError("깨진 출력"))

    result = await _classifier(judge).classify(_snapshot(), run_key="attempt_1")

    assert len(result.changes) == 1


@pytest.mark.asyncio
async def test_판정이_상한을_넘으면_추출_결과를_씁니다() -> None:
    spec = PRECISION.model_copy(update={"timeout_seconds": 0.01})

    result = await _classifier(SlowModel(), spec=spec).classify(_snapshot(), run_key="attempt_1")

    assert len(result.changes) == 1


@pytest.mark.asyncio
async def test_판정이_없으면_지금처럼_추출_결과를_씁니다() -> None:
    result = await _classifier(None).classify(_snapshot(), run_key="attempt_1")

    assert len(result.changes) == 1


@pytest.mark.asyncio
async def test_판정할_명제가_없으면_부르지_않습니다() -> None:
    judge = CapturingModel(_verdicts())
    spec = PRECISION.model_copy(update={"judged_kinds": frozenset({ProposalKind.ISSUE})})

    await _classifier(judge, spec=spec).classify(_snapshot(), run_key="attempt_1")

    assert judge.calls == 0


@pytest.mark.asyncio
async def test_판정에는_맥락_발화_명제를_한국어_문구_통로_전과_같은_바이트로_싣습니다() -> None:
    """문구를 파일로 옮겨도 운영 한국어 입력은 그대로여야 프롬프트 캐시와 판정이 흔들리지 않습니다."""
    judge = CapturingModel(_verdicts())

    await _classifier(judge).classify(_snapshot(), run_key="attempt_1")

    assert judge.messages[0] == (
        "판정 기준\n## 앞 맥락\n## 이번 발화\n[1] 금요일에 배포한다\n"
        "## 판정할 명제\n1. DECISION · 근거 [1] · 금요일에 배포한다"
    )


@pytest.mark.asyncio
async def test_판정_수를_관측에_넘깁니다() -> None:
    observer = PrecisionObserver()
    judge = CapturingModel(_verdicts({"item": 1, "verdict": "DROP", "kind": None}))

    await _classifier(judge, observer).classify(_snapshot(), run_key="attempt_1")

    assert cast(PrecisionOutcome, observer.judged_calls[0]["outcome"]).dropped == 1


@pytest.mark.asyncio
async def test_판정_실패를_관측에_넘깁니다() -> None:
    observer = PrecisionObserver()
    judge = CapturingModel(error=ValueError("깨진 출력"))

    await _classifier(judge, observer).classify(_snapshot(), run_key="attempt_1")

    assert cast(PrecisionOutcome, observer.judged_calls[0]["outcome"]).error == "ValueError"


@pytest.mark.asyncio
async def test_상한_밖_명제는_판정이_그_번호를_가리켜도_남습니다() -> None:
    creates = tuple(_create(content=f"명제 {n}") for n in (1, 2, 3))
    drops: list[dict[str, object]] = [
        {"item": n, "verdict": "DROP", "kind": None} for n in (1, 2, 3)
    ]
    judge = CapturingModel(_verdicts(*drops))
    spec = PRECISION.model_copy(update={"max_items": 2})

    result = await _classifier(judge, spec=spec, creates=creates).classify(
        _snapshot(), run_key="attempt_1"
    )

    assert [change.content for change in result.changes] == ["명제 3"]


@pytest.mark.asyncio
async def test_새로_만들_수_없는_종류로의_변경은_원래_종류로_남깁니다() -> None:
    judge = CapturingModel(_verdicts({"item": 1, "verdict": "RECLASSIFY", "kind": "AGENDA"}))

    result = await _classifier(judge).classify(_snapshot(), run_key="attempt_1")

    assert result.changes[0].kind is ProposalKind.DECISION


def test_항목이_전부_틀리면_판정_실패입니다() -> None:
    body = _verdicts({"item": 1, "verdict": "MAYBE", "kind": None})

    with pytest.raises(ValidationError):
        parse_precision_output(body)


# --- 바깥 마감 ------------------------------------------------------------

_OUTER = LANE.model_copy(update={"model_timeout_seconds": 0.5})
_LONG_JUDGE = PRECISION.model_copy(update={"timeout_seconds": 30})


async def _tick(
    classifier: LiveContextClassifier,
) -> tuple[AttemptStatus | None, FakeApplyRequestWriter]:
    writer = FakeApplyRequestWriter(PAYLOAD)
    report = await _service(
        classifier=classifier, writer=writer, lane=_OUTER, run_keys=_RunKeys(RUN)
    ).tick()
    return report.notes[0].attempt_status, writer


@pytest.mark.asyncio
async def test_바깥_마감이_판정_상한보다_먼저_오면_cycle_은_추출_결과로_처리됩니다() -> None:
    status, _ = await _tick(_classifier(SlowModel(), spec=_LONG_JUDGE))

    assert status is AttemptStatus.PROCESSED


@pytest.mark.asyncio
async def test_바깥_마감에_끊긴_판정은_추출_결과를_적용합니다() -> None:
    _, writer = await _tick(_classifier(SlowModel(), spec=_LONG_JUDGE))

    assert len(writer.calls[0][1].changes) == 1


@pytest.mark.asyncio
async def test_바깥_마감에_끊긴_판정은_사유를_관측에_넘깁니다() -> None:
    observer = PrecisionObserver()

    await _tick(_classifier(SlowModel(), observer, spec=_LONG_JUDGE))

    assert cast(PrecisionOutcome, observer.judged_calls[0]["outcome"]).skipped == "cancelled"


@pytest.mark.asyncio
async def test_추출_전에_바깥_마감이_오면_cycle_은_실패합니다() -> None:
    status, _ = await _tick(_classifier(CapturingModel(_verdicts()), extractor=SlowModel()))

    assert status is AttemptStatus.FAILED


@pytest.mark.asyncio
async def test_판정이_마감_안에_끝나면_판정_결과를_적용합니다() -> None:
    judge = CapturingModel(_verdicts({"item": 1, "verdict": "DROP", "kind": None}))

    _, writer = await _tick(_classifier(judge))

    assert writer.calls[0][1].changes == ()


@pytest.mark.asyncio
async def test_결과는_추출_뒤_판정_순서로_나옵니다() -> None:
    judge = CapturingModel(_verdicts({"item": 1, "verdict": "DROP", "kind": None}))

    results = [
        result
        async for result in _classifier(judge).stream_results(_snapshot(), run_key="attempt_1")
    ]

    assert [len(result.changes) for result in results] == [1, 0]
