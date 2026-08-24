from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus, CloseReason
from tests.evaluation.live_context.matching import ExpectedUnit, QuestionAnswerSet, Support

FIXTURE = Path("tests/fixtures/live_context/cases.yml")
SMOKE_CASE_NAMES = (
    "dissent_and_issue_are_separate_units",
    "omitted_subject",
    "retraction",
    "question_resolution",
    "bare_backchannel",
)


@dataclass(frozen=True, slots=True)
class PublicSmokeCase:
    name: str
    snapshot: ClassificationSnapshot
    expected_units: tuple[ExpectedUnit, ...]
    question_answer_sets: tuple[QuestionAnswerSet, ...] = ()
    require_empty: bool = False


def load_public_smoke_cases() -> tuple[PublicSmokeCase, ...]:
    raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    by_name = {item["name"]: item for item in cast(list[dict[str, Any]], raw["cases"])}
    return tuple(_case(name, by_name[name]) for name in SMOKE_CASE_NAMES)


def _case(name: str, raw: dict[str, Any]) -> PublicSmokeCase:
    snapshot = _snapshot(cast(dict[str, Any], raw["snapshot"]))
    expected = _expectation(name)
    return PublicSmokeCase(name, snapshot, *expected)


def _expectation(
    name: str,
) -> tuple[tuple[ExpectedUnit, ...], tuple[QuestionAnswerSet, ...], bool]:
    line = frozenset({2})
    if name == "dissent_and_issue_are_separate_units":
        units = (_unit("CREATE", "ISSUE", line, content_any=(("runbook",),)),)
        return units, (), False
    if name == "omitted_subject":
        units = (
            _unit(
                "CORRECT",
                "DECISION",
                line,
                target_ordinal=1,
                content_any=(("결제 API",), ("금요일",)),
            ),
        )
        return units, (), False
    if name == "retraction":
        units = (_unit("RETRACT", "DECISION", line, target_ordinal=1),)
        return units, (), False
    if name == "question_resolution":
        units = (
            _unit(
                "RESOLVE",
                "STATUS_REPORT",
                line,
                target_ordinal=2,
                content_any=(("결제 API",), ("완료",)),
            ),
        )
        return units, (QuestionAnswerSet(2, units),), False
    if name == "bare_backchannel":
        return (), (), True
    raise ValueError(f"알 수 없는 public smoke case입니다: {name}")


def _unit(
    operation: str,
    kind: str,
    evidence_lines: frozenset[int],
    *,
    target_ordinal: int | None = None,
    content_any: tuple[tuple[str, ...], ...] = (),
) -> ExpectedUnit:
    return ExpectedUnit(
        unit_id=f"smoke-{operation.lower()}",
        support=Support.SUPPORTED,
        evidence_lines=evidence_lines,
        expected_operation=operation,
        expected_kind=kind,
        expected_target_ordinal=target_ordinal,
        content_any=content_any,
    )


def _snapshot(raw: dict[str, Any]) -> ClassificationSnapshot:
    return ClassificationSnapshot(
        snapshot_key=raw["snapshotKey"],
        note_id=parse_tsid(raw["noteId"]),
        meeting_ended=raw["meetingEnded"],
        max_sequence=raw["maxSequence"],
        boundary_sequence=raw["boundarySequence"],
        from_sequence=raw["fromSequence"],
        to_sequence=raw["toSequence"],
        batch=tuple(_segment(item) for item in raw["batch"]),
        before_sequence=tuple(_segment(item) for item in raw["beforeSequence"]),
        candidates=tuple(_candidate(item) for item in raw["candidates"]),
    )


def _segment(raw: dict[str, Any]) -> TranscriptSegment:
    return TranscriptSegment(parse_tsid(raw["segmentId"]), raw["sequence"], raw["text"])


def _candidate(raw: dict[str, Any]) -> CandidateHead:
    close_reason = raw["closeReason"]
    return CandidateHead(
        candidate_id=parse_tsid(raw["candidateId"]),
        ordinal=raw["ordinal"],
        revision=raw["revision"],
        kind=CandidateKind(raw["kind"]),
        status=CandidateStatus(raw["status"]),
        close_reason=None if close_reason is None else CloseReason(close_reason),
        content=raw["content"],
        created_sequence=raw["createdSequence"],
        last_evidence_sequence=raw["lastEvidenceSequence"],
        ai_semantic_revision_count=raw["aiSemanticRevisionCount"],
    )
