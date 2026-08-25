from dataclasses import replace

import pytest

from heymoa.application.dto.live_context import (
    AmendDelta,
    CreateDelta,
    ReaffirmDelta,
    RenderedLine,
    ResolveDelta,
    ResolvedEvidence,
    ResolveResult,
    RetractDelta,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, EvidenceRole, LineSource
from tests.evaluation.live_context.cases import EvaluationPins
from tests.evaluation.live_context.quality import actual_units, validate_result_pins
from tests.unit.evaluation.live_context_quality_fixtures import (
    CANDIDATE,
    SEGMENT,
    candidate,
    result,
)


def test_classification_result를_operation별_actual_unit으로_펼친다() -> None:
    line = RenderedLine(1, LineSource.BATCH, SEGMENT, 1, 0, 4, "a" * 64)
    evidence = (ResolvedEvidence(EvidenceRole.SUPPORTS, line),)
    resolved = result(
        (
            CreateDelta(1, CandidateKind.ISSUE, "새 이슈", evidence, ()),
            AmendDelta(2, CANDIDATE, 1, "수정 질문", evidence, ()),
            RetractDelta(3, CANDIDATE, 1, evidence, ()),
            ResolveDelta(
                4,
                CANDIDATE,
                1,
                (ResolveResult(1, CandidateKind.DECISION, "결제 진행", evidence, ()),),
            ),
            ReaffirmDelta(5, CANDIDATE, 1, evidence, ()),
        )
    )

    units = actual_units(resolved, (candidate(),))

    assert [(unit.operation, unit.kind, unit.target_ordinal) for unit in units] == [
        ("CREATE", "ISSUE", None),
        ("AMEND", "QUESTION", 1),
        ("RETRACT", "QUESTION", 1),
        ("RESOLVE", "DECISION", 1),
        ("REAFFIRM", "QUESTION", 1),
    ]
    assert [unit.content for unit in units] == ["새 이슈", "수정 질문", "", "결제 진행", ""]
    assert all(unit.evidence_lines == frozenset({1}) for unit in units)


def test_result가_snapshot에_없는_target을_가리키면_평가를_중단한다() -> None:
    resolved = result((RetractDelta(1, parse_tsid("0000000000004"), 1, (), ()),))

    with pytest.raises(ValueError, match="snapshot에 없는 target"):
        actual_units(resolved, (candidate(),))


def test_result_version이_private_artifact_pin과_다르면_점수를_내지_않는다() -> None:
    pins = EvaluationPins(
        "gpt-5.6-luna/low",
        "sha256:" + "3" * 64,
        "tiktoken:0.13.0:o200k_base",
        "v1",
    )

    with pytest.raises(ValueError, match="modelVersion"):
        validate_result_pins(replace(result(()), model_version="unpinned"), pins)
