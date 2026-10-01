"""자리마다 채점이 쓰는 것입니다. 루브릭·판정 단위를 푸는 법·규칙 층·주장 판정 단위를 자리 이름으로 고릅니다.

**자리를 `if` 로 가르지 않습니다.** 채점 루프는 자리를 모르고 여기서 고른 것만 부릅니다. 규칙 층의 판정 모양은
자리마다 다르지만(채팅은 케이스 하나에 판정 하나) 여기서 `RuleCheck` 한 어휘로 옮깁니다.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from benchmarks.chat.answers import check_answers
from benchmarks.chat.cases import ChatCase
from benchmarks.chat.checks import CaseVerdict, check_case
from benchmarks.chat.expectations import Expectation
from benchmarks.chat.expectations import load_expectations as load_chat_expectations
from benchmarks.chat.subjects import chat_statements, chat_subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.references import References, load_references
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.grading.claims.judging import ClaimSeat
from benchmarks.grading.grades import RuleCheckLog, RuleCheckRecord
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.live.checks import check_session
from benchmarks.live.expectations import SessionExpectation
from benchmarks.live.expectations import load_expectations as load_live_expectations
from benchmarks.live.subjects import live_statements, live_subjects
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.claims import (
    evaluation_statements,
    relation_units,
    summary_loss,
    summary_statements,
)
from benchmarks.meeting.subjects import (
    analysis_subjects,
    evaluation_subjects,
    relation_subjects,
    summary_subjects,
)
from benchmarks.meeting.summary_loss import (
    loss_input,
    pair_input,
    summary_claims,
    summary_units,
)
from benchmarks.project.claims import project_relation_units
from benchmarks.project.relation_checks import check_relation_row
from benchmarks.project.subjects import project_relation_subjects, project_summary_subjects
from benchmarks.project.summary_checks import check_summary_row
from benchmarks.settings import GradingSettings

__all__ = [
    "RUBRIC_OF",
    "RuleExecutionReceipt",
    "load_claim_seat",
    "load_rule_layer",
    "record_rule_checks",
    "subjects_of",
]

SubjectsOf = Callable[[Row, Any], tuple[Subject, ...]]
RuleLayer = Callable[[Row, Any], tuple[RuleCheck, ...]]
"""기록 한 줄과 그 케이스로 규칙 층 판정을 냅니다. 모델을 부르지 않습니다."""

RUBRIC_OF = {
    Workflow.ANALYSIS: "analysis-item",
    Workflow.CHAT: "chat-turn",
    Workflow.LIVE: "live-batch",
    Workflow.MEETING_RELATION: "meeting-relation",
    Workflow.MEETING_EVALUATION: "meeting-evaluation",
    Workflow.MEETING_SUMMARY: "meeting-summary",
    Workflow.SUMMARY_LOSS: "meeting-summary",
    Workflow.PROJECT_RELATION: "project-change",
    Workflow.PROJECT_SUMMARY: "project-summary",
}
"""자리마다 채점에 쓰는 루브릭입니다."""

_EXPECTATION = "expectation"
"""케이스 기대 전부를 판정 하나로 모으는 자리의 규칙 이름입니다."""

_EXPECT = "expect"


@dataclass(frozen=True, slots=True)
class RuleExecutionReceipt:
    """실제 rule layer 호출이 만든 전체 레코드입니다."""

    records: tuple[RuleCheckRecord, ...]


def subjects_of(workflow: Workflow, grading: GradingSettings) -> SubjectsOf:
    """자리마다 기록 한 줄을 판정 단위로 푸는 법입니다."""
    by_workflow: dict[Workflow, SubjectsOf] = {
        Workflow.ANALYSIS: analysis_subjects,
        Workflow.CHAT: chat_subjects,
        Workflow.LIVE: partial(live_subjects, context_lines=grading.live_context_lines),
        Workflow.MEETING_RELATION: relation_subjects,
        Workflow.MEETING_EVALUATION: evaluation_subjects,
        Workflow.MEETING_SUMMARY: summary_subjects,
        Workflow.SUMMARY_LOSS: summary_units,
        Workflow.PROJECT_RELATION: project_relation_subjects,
        Workflow.PROJECT_SUMMARY: project_summary_subjects,
    }
    return by_workflow[workflow]


def load_rule_layer(
    workflow: Workflow,
    dataset: str,
    datasets: Path,
    *,
    case_ids: tuple[str, ...] | None = None,
    expectation_sha256: Mapping[str, str] | None = None,
) -> RuleLayer:
    """자리의 규칙 층입니다. 기대값을 데이터셋에서 따로 읽는 자리(채팅·실시간)는 여기서 한 번 읽습니다."""
    samples = datasets / "samples" / load_card(dataset, root=datasets).name
    loaders: dict[Workflow, Callable[[], RuleLayer]] = {
        Workflow.ANALYSIS: lambda: _no_rule_layer,
        Workflow.CHAT: lambda: partial(_chat_checks, load_chat_expectations(samples)),
        Workflow.LIVE: lambda: partial(
            _live_checks,
            load_live_expectations(samples / _EXPECT, case_ids, expectation_sha256),
        ),
        Workflow.MEETING_RELATION: lambda: _meeting_checks,
        Workflow.MEETING_EVALUATION: lambda: _meeting_checks,
        Workflow.MEETING_SUMMARY: lambda: _meeting_checks,
        Workflow.SUMMARY_LOSS: lambda: partial(
            _live_checks,
            load_live_expectations(samples / _EXPECT, case_ids, expectation_sha256),
        ),
        Workflow.PROJECT_RELATION: lambda: check_relation_row,
        Workflow.PROJECT_SUMMARY: lambda: check_summary_row,
    }
    return loaders[workflow]()


def record_rule_checks(
    layer: RuleLayer, rows: tuple[Row, ...], cases: Mapping[str, Any], log: RuleCheckLog
) -> RuleExecutionReceipt:
    """케이스마다 규칙 층을 돌려 `log` 를 새로 씁니다. 실패한 케이스도 규칙 층이 미적용으로 남깁니다.

    규칙 층이 기록 한 줄을 읽다 터지면 그 줄만 미적용으로 남기고 다음 줄로 갑니다.
    """
    log.reset()
    recorded: list[RuleCheckRecord] = []
    for row in rows:
        try:
            checks = layer(row, cases[row["case_id"]])
        except Exception as error:  # noqa: BLE001 — 읽지 못한 줄도 미적용으로 남기고 계속합니다.
            reason = f"규칙 층이 이 줄을 읽지 못했습니다: {type(error).__name__}: {error}"
            checks = (RuleCheck("rule_layer", "row", Verdict.NOT_APPLIED, reason),)
        for check in checks:
            record = RuleCheckRecord.of(row, check)
            log.append(record)
            recorded.append(record)
    return RuleExecutionReceipt(tuple(recorded))


def load_claim_seat(workflow: Workflow, dataset: str, datasets: Path) -> ClaimSeat:
    """자리의 주장 판정 단위입니다. 비운 자리는 주장 판정을 하지 않습니다.

    옛 분석 자리는 실행기가 돌리지 않고, 프로젝트 개념 요약은 과제 2 의 근거 범위 문장이 승인 지식을 정의하지 않아
    비워 둡니다. 회의 요약의 기준 요약은 데이터셋 색인의 참조 절에서 읽습니다.
    """
    seats: dict[Workflow, Callable[[], ClaimSeat]] = {
        Workflow.CHAT: lambda: ClaimSeat(statements=chat_statements),
        Workflow.LIVE: lambda: ClaimSeat(statements=live_statements),
        Workflow.MEETING_SUMMARY: lambda: ClaimSeat(
            statements=summary_statements,
            loss=partial(summary_loss, _load_references(dataset, datasets)),
        ),
        Workflow.SUMMARY_LOSS: lambda: ClaimSeat(
            statements=summary_claims,
            loss=partial(loss_input, _load_references(dataset, datasets)),
            pair=pair_input,
        ),
        Workflow.MEETING_EVALUATION: lambda: ClaimSeat(statements=evaluation_statements),
        Workflow.MEETING_RELATION: lambda: ClaimSeat(relations=relation_units),
        Workflow.PROJECT_RELATION: lambda: ClaimSeat(relations=project_relation_units),
    }
    return seats.get(workflow, ClaimSeat)()


def _load_references(dataset: str, datasets: Path) -> Mapping[str, References] | None:
    return load_references(load_card(dataset, root=datasets), root=datasets)


def _no_rule_layer(row: Row, case: object) -> tuple[RuleCheck, ...]:
    return (RuleCheck(_EXPECTATION, "row", Verdict.NOT_APPLIED, "이 자리에는 규칙 층이 없습니다"),)


def _meeting_checks(row: Row, case: MeetingCase) -> tuple[RuleCheck, ...]:
    return case.check(row)


def _chat_checks(
    expectations: Mapping[str, Expectation], row: Row, case: object
) -> tuple[RuleCheck, ...]:
    """케이스 기대 대조와 턴마다의 정답 회수입니다. 케이스를 못 읽은 줄은 정답 회수를 판정하지 않습니다."""
    answers = check_answers(row, case) if isinstance(case, ChatCase) else ()
    return (*_to_checks(check_case(row, expectations.get(row["case_id"]))), *answers)


def _to_checks(verdict: CaseVerdict) -> tuple[RuleCheck, ...]:
    """케이스 판정 하나와, 대조하지 않은 기대 키마다 미적용 한 줄입니다."""
    reason = (
        verdict.reason if verdict.verdict is Verdict.NOT_APPLIED else "; ".join(verdict.violations)
    )
    unapplied = (
        RuleCheck(_EXPECTATION, key, Verdict.NOT_APPLIED, "규칙 층이 대조하지 않는 기대입니다")
        for key in verdict.unapplied
    )
    return (RuleCheck(_EXPECTATION, "case", verdict.verdict, reason), *unapplied)


def _live_checks(
    expectations: Mapping[str, SessionExpectation], row: Row, case: object
) -> tuple[RuleCheck, ...]:
    expectation = expectations.get(row["case_id"])
    if expectation is None:
        return (RuleCheck(_EXPECTATION, "session", Verdict.NOT_APPLIED, "기대값이 없습니다"),)
    return check_session(expectation, row)
