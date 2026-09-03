import hashlib
from enum import StrEnum
from typing import Any

from heymoa.application.dto.live_context import CandidateHead, ClassificationSnapshot
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.live.inputs.context import build_model_input
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.evaluation.live_context._case_contract.models import EvaluationPins
from tests.evaluation.live_context._case_contract.primitives import (
    canonical,
    expect,
    keys,
    sha,
    string,
)
from tests.evaluation.live_context.matching import ExpectedUnit, QuestionAnswerSet, Support


class LineSource(StrEnum):
    """모델에게 보인 줄이 앞 맥락(WINDOW)인가 이번 배치(BATCH)인가.

    렌더 개념이라 domain 이 아니라 eval 의 case 계약만 씁니다 (APP-545).
    """

    WINDOW = "WINDOW"
    BATCH = "BATCH"


def validate_expected(
    snapshot: ClassificationSnapshot,
    units: tuple[ExpectedUnit, ...],
    questions: tuple[QuestionAnswerSet, ...],
    raw_item_ids: frozenset[str] | None,
) -> None:
    # 평가 케이스의 줄 번호는 앞 맥락과 이번 발화를 한 번호 공간으로 셉니다.
    model_input = build_model_input(snapshot, TiktokenCodec())
    line_sources = {
        **dict.fromkeys(range(1, len(model_input.window) + 1), LineSource.WINDOW),
        **{
            len(model_input.window) + number: LineSource.BATCH
            for number in range(1, len(model_input.batch) + 1)
        },
    }
    candidates = {candidate.ordinal: candidate for candidate in snapshot.candidates}
    targets = tuple(question.target_ordinal for question in questions)
    expect(len(set(targets)) == len(targets), "duplicate Question target")
    all_units = (*units, *(unit for question in questions for unit in question.required_results))
    unique: dict[str, ExpectedUnit] = {}
    for unit in all_units:
        previous = unique.setdefault(unit.unit_id, unit)
        expect(previous == unit, "conflicting duplicate unitId")
    expect(raw_item_ids == frozenset(unique), "raw label/adjudicated unit coverage mismatch")
    for unit in all_units:
        expect(
            bool(unit.evidence_lines) and unit.evidence_lines <= line_sources.keys(),
            "evidence line mismatch",
        )
        expect(
            all(line_sources[line] is LineSource.BATCH for line in unit.evidence_lines),
            "BATCH evidence line mismatch",
        )
        _validate_target(unit, candidates)
    for question in questions:
        _validate_question(question, candidates)


def validate_provenance(
    value: dict[str, Any],
    units: list[Any],
    questions: list[Any],
    pins: EvaluationPins,
    human_hash: str | None,
    codex_hash: str | None,
) -> None:
    keys(
        value,
        {
            "classifierModel",
            "classifierEffort",
            "classifierPromptVersion",
            "classifierPromptSha256",
            "classifierInputSha256",
            "classifierOutputSha256",
            "humanLabelSha256",
            "codexLabelSha256",
            "adjudicatedLabelSha256",
            "adjudicator",
            "reasonCode",
        },
        "case annotation",
    )
    expect(
        f"{string(value, 'classifierModel')}/{string(value, 'classifierEffort')}"
        == pins.model_version,
        "classifier model/effort mismatch",
    )
    prompt_version = string(value, "classifierPromptVersion")
    prompt_sha = sha(value, "classifierPromptSha256")
    expect(
        prompt_version == pins.prompt_version == f"sha256:{prompt_sha}",
        "classifier prompt mismatch",
    )
    sha(value, "classifierInputSha256")
    sha(value, "classifierOutputSha256")
    expect(sha(value, "humanLabelSha256") == human_hash, "humanLabelSha256 mismatch")
    expect(sha(value, "codexLabelSha256") == codex_hash, "codexLabelSha256 mismatch")
    labels = {"semanticUnits": units, "questionAnswerSets": questions}
    expected = hashlib.sha256(canonical(labels)).hexdigest()
    expect(sha(value, "adjudicatedLabelSha256") == expected, "adjudicatedLabelSha256 mismatch")
    string(value, "adjudicator")
    string(value, "reasonCode")


def _validate_target(unit: ExpectedUnit, candidates: dict[int, CandidateHead]) -> None:
    if unit.expected_operation == Operation.CREATE.value:
        expect(unit.expected_target_ordinal is None, "CREATE target ordinal mismatch")
        return
    if unit.expected_operation is None:
        return
    expect(unit.expected_target_ordinal in candidates, "target ordinal mismatch")
    if unit.expected_operation not in {
        Operation.AMEND.value,
        Operation.CORRECT.value,
        Operation.RETRACT.value,
        Operation.REAFFIRM.value,
    }:
        return
    ordinal = unit.expected_target_ordinal
    assert ordinal is not None
    operation_target = candidates[ordinal]
    expect(unit.expected_kind == operation_target.kind.value, "target kind mismatch")


def _validate_question(question: QuestionAnswerSet, candidates: dict[int, CandidateHead]) -> None:
    question_target = candidates.get(question.target_ordinal)
    expect(
        question_target is not None
        and question_target.kind is ProposalKind.QUESTION
        and question_target.status is ProposalStatus.OPEN,
        "Question target ordinal mismatch",
    )
    expect(
        all(unit.support is Support.SUPPORTED for unit in question.required_results),
        "RESOLVE result support mismatch",
    )
    expect(
        all(
            unit.expected_operation == Operation.RESOLVE.value
            and unit.expected_target_ordinal == question.target_ordinal
            for unit in question.required_results
        ),
        "Question required result mismatch",
    )
    expect(
        all(
            unit.expected_kind != ProposalKind.QUESTION.value for unit in question.required_results
        ),
        "RESOLVE result kind mismatch",
    )
    expect(
        all(bool(unit.content_any) for unit in question.required_results),
        "RESOLVE result contentAny mismatch",
    )
