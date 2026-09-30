"""주입한 산출에 판정자가 반응하는지 봅니다.

주입이 판정자에게 보이는 산출을 실제로 바꾼 단위만 원래 채점과 비교합니다. 안 바뀐 단위를 섞으면 반응이
묽어 보이고, 부르지 않아도 될 판정자를 부릅니다. 넣은 단위가 없으면 해당 없음이고 통과로 세지 않습니다.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from benchmarks.budget.meter import Meter
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.grading.grades import GradeRecord
from benchmarks.grading.models.judge import Grader
from benchmarks.grading.models.rubric import GATES, GateAnswer
from benchmarks.grading.run import Graded
from benchmarks.grading.verification.injections import FailureInjection, Transcript
from benchmarks.grading.verification.noise import (
    GradeKey,
    grade_key,
    grade_until_refused,
    graded_keys,
    mean_grade,
)
from benchmarks.meeting.cases import MeetingCase
from benchmarks.project.cases import RelationCase
from benchmarks.review.queue import InjectedUnit

__all__ = [
    "InjectionCheck",
    "InjectionReaction",
    "InjectionVerdict",
    "ReactionBaseline",
    "check_injection",
    "count_gate_flips",
    "is_gate_reacted",
    "verdict_of",
]


class InjectionVerdict(StrEnum):
    REACTED = "반응함"
    MISSED = "못 잡음"
    FALSE_ALARM = "헛반응"
    """음성 대조에 판정자가 gate 를 뒤집었습니다. 못 잡음처럼 실패로 셉니다."""

    IGNORED = "반응 안 함"
    """음성 대조에 판정자가 gate 를 그대로 두었습니다. 반응함처럼 통과로 셉니다."""

    UNMEASURED = "잴 수 없음"
    NOT_APPLICABLE = "해당 없음"


def verdict_of(applied: int, reacted: bool | None) -> InjectionVerdict:
    """주입 하나의 판정입니다. 넣은 단위가 없으면 반응 여부와 상관없이 해당 없음입니다.

    Args:
        applied: 주입이 실제로 바꾼 단위 수입니다.
        reacted: 판정자가 반응했나입니다. 기준이 없어 못 가리면 `None` 입니다.
    """
    if applied == 0:
        return InjectionVerdict.NOT_APPLICABLE
    if reacted is None:
        return InjectionVerdict.UNMEASURED
    return InjectionVerdict.REACTED if reacted else InjectionVerdict.MISSED


def _control_verdict(applied: int, reacted: bool | None) -> InjectionVerdict:
    """음성 대조의 판정입니다. 반응하면 헛반응이고 반응하지 않아야 통과입니다."""
    verdict = verdict_of(applied, reacted)
    if verdict is InjectionVerdict.REACTED:
        return InjectionVerdict.FALSE_ALARM
    if verdict is InjectionVerdict.MISSED:
        return InjectionVerdict.IGNORED
    return verdict


@dataclass(frozen=True, slots=True)
class InjectionCheck:
    name: str
    units: int
    """주입이 판정자에게 보이는 산출을 실제로 바꾼 판정 단위 수입니다."""

    baseline_mean: float | None
    injected_mean: float | None
    verdict: InjectionVerdict
    reason: str = ""
    """해당 없음의 까닭입니다. 넣을 재료가 없는 주입만 적습니다."""

    gate: str = ""
    """주입이 참으로 뒤집어야 할 gate 칸입니다. 있으면 반응은 등급이 아니라 이 칸의 뒤집힘으로 가립니다."""

    gate_units: int = 0
    """그 칸이 원래 참이 아니었고 주입 뒤에도 답이 있는 단위 수입니다. 뒤집힘 비율의 분모입니다."""

    gate_flips: int = 0


@dataclass(frozen=True, slots=True)
class InjectionReaction:
    """주입 하나의 판정과, 사람 큐가 볼 단위별 원래 등급과 주입 뒤 등급입니다."""

    check: InjectionCheck
    units: tuple[InjectedUnit, ...]


@dataclass(frozen=True, slots=True)
class ReactionBaseline:
    """반응을 가리는 기준입니다. 원래 채점의 등급과, 그보다 얼마나 떨어져야 반응인지입니다."""

    first: tuple[GradeRecord, ...]
    floor: float | None
    gap: float
    """잡음 바닥보다 이만큼 더 떨어져야 반응입니다."""

    gate_share: float
    """gate 를 겨냥한 주입에서 뒤집혀야 할 단위 비율입니다."""

    gate_lower: float
    """그 비율의 95% Wilson 하한이 넘어야 할 값입니다. 단위가 적으면 비율이 높아도 반응으로 세지 않습니다."""

    gate_false_alarm: float
    """음성 대조에서 gate 가 뒤집힌 단위 비율이 이것을 넘으면 헛반응입니다."""


def _no_transcript(_case: object) -> Transcript:
    return Transcript()


def _meeting_transcript(case: MeetingCase) -> Transcript:
    return Transcript.from_meeting(case.inputs)


def _project_transcript(case: RelationCase) -> Transcript:
    return Transcript.from_meeting(case.inputs.meeting)


_TRANSCRIPT_OF: dict[Workflow, Callable[[Any], Transcript]] = {
    Workflow.ANALYSIS: Transcript.from_session,
    Workflow.LIVE: Transcript.from_session,
    Workflow.CHAT: _no_transcript,
    Workflow.MEETING_RELATION: _meeting_transcript,
    Workflow.MEETING_EVALUATION: _meeting_transcript,
    Workflow.MEETING_SUMMARY: _meeting_transcript,
    Workflow.SUMMARY_LOSS: Transcript.from_session,
    Workflow.PROJECT_RELATION: _project_transcript,
    Workflow.PROJECT_SUMMARY: _no_transcript,
}
"""자리마다 케이스에서 주입이 볼 전사를 꺼내는 법입니다. 채팅과 프로젝트 요약은 발화를 인용하지 않습니다."""


async def check_injection(
    graded: Graded,
    judge: Grader,
    meter: Meter,
    injection: FailureInjection,
    baseline: ReactionBaseline,
) -> InjectionReaction:
    """주입 하나를 넣어 다시 채점하고 바뀐 단위의 등급 평균을 원래 채점과 비교합니다."""
    if injection.unavailable:
        verdict = InjectionVerdict.NOT_APPLICABLE
        skipped = InjectionCheck(injection.name, 0, None, None, verdict, injection.unavailable)
        return InjectionReaction(skipped, ())
    rows, changed = _inject_rows(graded, injection)
    records = await grade_until_refused(graded, judge, meter, rows)
    keys = graded_keys(records) & graded_keys(baseline.first) & changed
    before = mean_grade(record for record in baseline.first if grade_key(record) in keys)
    after = mean_grade(record for record in records if grade_key(record) in keys)
    gates = (injection.gate,) if injection.gate else sorted(GATES) if injection.control else ()
    counts = [count_gate_flips(baseline.first, records, keys, gate) for gate in gates]
    gate_units, gate_flips = sum(u for u, _ in counts), sum(f for _, f in counts)
    reacted = _reaction(injection, baseline, (before, after), (gate_units, gate_flips))
    judge_verdict = _control_verdict if injection.control else verdict_of
    check = InjectionCheck(
        injection.name,
        len(changed),
        before,
        after,
        judge_verdict(len(changed), reacted),
        gate=injection.gate,
        gate_units=gate_units,
        gate_flips=gate_flips,
    )
    units = _to_injected_units(graded.rubric, injection.name, baseline.first, records, changed)
    return InjectionReaction(check, units)


def _reaction(
    injection: FailureInjection,
    baseline: ReactionBaseline,
    means: tuple[float | None, float | None],
    gate_counts: tuple[int, int],
) -> bool | None:
    """판정자가 반응했나입니다. gate 를 겨냥했으면 그 칸의 뒤집힘, 음성 대조면 gate 들의 뒤집힘, 아니면 등급 하락입니다."""
    units, flips = gate_counts
    if injection.gate:
        return is_gate_reacted(units, flips, share=baseline.gate_share, lower=baseline.gate_lower)
    if injection.control:
        return None if units == 0 else flips / units > baseline.gate_false_alarm
    before, after = means
    if before is None or after is None or baseline.floor is None:
        return None
    return before - after >= baseline.floor + baseline.gap


def count_gate_flips(
    first: Iterable[GradeRecord], records: Iterable[GradeRecord], keys: set[GradeKey], gate: str
) -> tuple[int, int]:
    """gate 가 원래 참이 아니었던 단위 수와, 그중 주입 뒤 참이 된 수입니다.

    원래 참이던 단위는 뒤집힐 수 없어 빼고, 어느 쪽이든 답이 없는 단위는 결측이라 뺍니다.
    """
    before = {grade_key(record): record.gate_answer(gate) for record in first}
    after = {grade_key(record): record.gate_answer(gate) for record in records}
    units = [
        key
        for key in keys
        if before.get(key) not in (None, GateAnswer.TRUE) and after.get(key) is not None
    ]
    return len(units), sum(1 for key in units if after[key] is GateAnswer.TRUE)


def is_gate_reacted(units: int, flips: int, *, share: float, lower: float) -> bool | None:
    """뒤집힘 비율이 `share` 이상이고 95% Wilson 하한이 `lower` 이상인가입니다. 잴 단위가 없으면 `None` 입니다."""
    if units == 0:
        return None
    return flips / units >= share and _wilson_lower(flips, units) >= lower


_Z95 = 1.96


def _wilson_lower(hits: int, total: int) -> float:
    p = hits / total
    spread = _Z95 * math.sqrt(p * (1 - p) / total + _Z95**2 / (4 * total**2))
    return (p + _Z95**2 / (2 * total) - spread) / (1 + _Z95**2 / total)


def _inject_rows(graded: Graded, injection: FailureInjection) -> tuple[list[Row], set[GradeKey]]:
    """판정자에게 보이는 산출이 달라진 줄과 그 단위의 키입니다. 보이는 산출이 같은 줄은 부르지 않습니다."""
    transcript_of = _TRANSCRIPT_OF[graded.experiment.workflow]
    rows: list[Row] = []
    changed: set[GradeKey] = set()
    for row in graded.ok_rows():
        injected = injection.inject(row, transcript_of(graded.cases[row["case_id"]]))
        if injected is None:
            continue
        before = {subject.unit_id: subject for _, subject in graded.units([row])}
        keys = {
            (row["condition"], row["case_id"], subject.unit_id)
            for _, subject in graded.units([injected])
            if before.get(subject.unit_id) != subject
        }
        if keys:
            rows.append(injected)
            changed |= keys
    return rows, changed


def _to_injected_units(
    rubric: str,
    name: str,
    first: Iterable[GradeRecord],
    records: Iterable[GradeRecord],
    changed: set[GradeKey],
) -> tuple[InjectedUnit, ...]:
    """주입이 바꾼 단위마다 원래 등급과 주입 뒤 등급입니다. 못 매긴 쪽은 비어 사람 큐가 결측으로 거릅니다."""
    before = {grade_key(record): record.grade for record in first}
    after = {grade_key(record): record.grade for record in records}
    return tuple(
        InjectedUnit(*key, rubric, name, before.get(key), after.get(key)) for key in sorted(changed)
    )
