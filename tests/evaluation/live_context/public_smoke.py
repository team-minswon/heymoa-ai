from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus, CloseReason
from tests.evaluation.live_context.matching import (
    ActualUnit,
    ExpectedUnit,
    MatchReport,
    QuestionAnswerSet,
    Support,
    match_units,
)
from tests.evaluation.live_context.quality import actual_units

FIXTURE = Path("tests/fixtures/live_context/cases.yml")
PUBLIC_FIXTURE = Path("tests/fixtures/live_context/public_smoke.yml")
SMOKE_CASE_NAMES = (
    "dissent_and_issue_are_separate_units",
    "decision_creation",
    "omitted_subject",
    "numeric_correction",
    "added_condition",
    "retraction",
    "explicit_reaffirmation",
    "question_resolution",
    "next_agenda_question_resolution",
    "followup_question_does_not_resolve",
    "unadopted_proposal_is_not_decision",
    "unrealized_risk_is_not_issue",
    "unvalidated_hypothesis_is_not_insight",
    "non_durable_backchannel",
    "rationale_and_insight_are_separate_units",
    "four_facets_do_not_partially_resolve",
    "agenda_creation",
    "agenda_transition",
    "unverified_completion_stays_unverified",
    "meeting_break_is_not_candidate",
)


@dataclass(frozen=True, slots=True)
class PublicSmokeCase:
    name: str
    snapshot: ClassificationSnapshot
    expected_units: tuple[ExpectedUnit, ...]
    question_answer_sets: tuple[QuestionAnswerSet, ...] = ()
    require_empty: bool = False


@dataclass(frozen=True, slots=True)
class PublicSmokeEvaluation:
    case: PublicSmokeCase
    result: ClassificationResult
    emitted: tuple[ActualUnit, ...]
    report: MatchReport
    failures: tuple[str, ...]

    def metric(self) -> dict[str, int]:
        return {
            "matched": self.report.matched_supported_units,
            "expected": len(self.case.expected_units),
            "emitted": len(self.emitted),
        }


@dataclass(frozen=True, slots=True)
class PublicSmokeBatch[Judged]:
    evaluations: tuple[PublicSmokeEvaluation, ...]
    judged: Judged | None
    execution_failures: tuple[str, ...] = ()
    judge_failure: str | None = None
    requested_case_names: tuple[str, ...] = ()

    @property
    def failures(self) -> tuple[str, ...]:
        evaluated = tuple(failure for item in self.evaluations for failure in item.failures)
        judge = () if self.judge_failure is None else (self.judge_failure,)
        return (*self.execution_failures, *evaluated, *judge)


async def run_public_smoke[Judged](
    cases: Sequence[PublicSmokeCase],
    classify: Callable[[PublicSmokeCase], Awaitable[ClassificationResult]],
    judge: Callable[[Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]]], Awaitable[Judged]],
) -> PublicSmokeBatch[Judged]:
    requested = tuple(case.name for case in cases)
    evaluations = []
    execution_failures = []
    for case in cases:
        try:
            evaluations.append(await _evaluate(case, classify))
        except Exception as error:  # noqa: BLE001 - case 호출 하나가 batch를 끊지 않습니다.
            execution_failures.append(f"{case.name}: {type(error).__name__}")
    completed = tuple(evaluations)
    try:
        judged = await judge(tuple((item.case, item.emitted) for item in completed))
    except Exception as error:  # noqa: BLE001 - matcher 결과를 잃지 않고 평가를 실패시킵니다.
        return PublicSmokeBatch(
            completed,
            None,
            tuple(execution_failures),
            f"judge: {type(error).__name__}",
            requested,
        )
    return PublicSmokeBatch(
        completed,
        judged,
        tuple(execution_failures),
        requested_case_names=requested,
    )


async def _evaluate(
    case: PublicSmokeCase,
    classify: Callable[[PublicSmokeCase], Awaitable[ClassificationResult]],
) -> PublicSmokeEvaluation:
    result = await classify(case)
    emitted = actual_units(result, case.snapshot.candidates)
    report = match_units(
        case.expected_units,
        emitted,
        question_answer_sets=case.question_answer_sets,
        raw_delta_saturated=result.raw_delta_saturated,
        semantic_unit_saturated=result.semantic_unit_saturated,
    )
    failures = _failures(case, emitted, report)
    return PublicSmokeEvaluation(case, result, emitted, report, failures)


def _failures(
    case: PublicSmokeCase,
    emitted: Sequence[ActualUnit],
    report: MatchReport,
) -> tuple[str, ...]:
    if case.require_empty:
        return () if not emitted else (f"{case.name}: durable 출력이 없어야 합니다: {emitted}",)
    failures = []
    if report.matched_supported_units != len(case.expected_units):
        failures.append(f"{case.name}: 필수 의미 단위를 찾지 못했습니다: {emitted}")
    if report.unmatched_actual_units:
        failures.append(f"{case.name}: 예상하지 않은 의미 단위가 있습니다: {emitted}")
    if report.false_question_closures:
        failures.append(f"{case.name}: 답이 불완전한 Question을 닫았습니다")
    return tuple(failures)


def load_public_smoke_cases() -> tuple[PublicSmokeCase, ...]:
    source_cases = {item["name"]: item for item in _rows(FIXTURE)}
    manifest = yaml.safe_load(PUBLIC_FIXTURE.read_text(encoding="utf-8"))
    if manifest.get("version") != 1:
        raise ValueError("public smoke dataset version이 1이 아닙니다")
    rows = tuple(cast(list[dict[str, Any]], manifest["cases"]))
    if tuple(row["name"] for row in rows) != SMOKE_CASE_NAMES:
        raise ValueError("public smoke dataset case 집합이나 순서가 계약과 다릅니다")
    return tuple(_case(row, source_cases) for row in rows)


def _rows(path: Path) -> tuple[dict[str, Any], ...]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return tuple(cast(list[dict[str, Any]], raw["cases"]))


def _case(raw: dict[str, Any], source_cases: dict[str, dict[str, Any]]) -> PublicSmokeCase:
    source_name = raw.get("sourceCase")
    source = raw if source_name is None else source_cases[source_name]
    snapshot = _snapshot(cast(dict[str, Any], source["snapshot"]))
    expected = _expectation(raw)
    return PublicSmokeCase(raw["name"], snapshot, *expected)


def _expectation(
    raw: dict[str, Any],
) -> tuple[tuple[ExpectedUnit, ...], tuple[QuestionAnswerSet, ...], bool]:
    units = tuple(_unit(item) for item in cast(list[dict[str, Any]], raw.get("expectedUnits", [])))
    target = raw.get("questionAnswerTargetOrdinal")
    questions = () if target is None else (QuestionAnswerSet(target, units),)
    return units, questions, bool(raw.get("requireEmpty", False))


def _unit(raw: dict[str, Any]) -> ExpectedUnit:
    return ExpectedUnit(
        unit_id=raw["unitId"],
        support=Support.SUPPORTED,
        evidence_lines=frozenset(cast(list[int], raw["evidenceLines"])),
        expected_operation=raw["operation"],
        expected_kind=raw["kind"],
        expected_target_ordinal=raw.get("targetOrdinal"),
        content_any=tuple(
            tuple(group) for group in cast(list[list[str]], raw.get("contentAny", []))
        ),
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
        context_from_sequence=(
            raw["beforeSequence"][0]["sequence"] if raw["beforeSequence"] else None
        ),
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
