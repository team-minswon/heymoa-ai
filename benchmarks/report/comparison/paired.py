"""여러 결과 폴더를 케이스·턴 단위로 맞대어 셉니다. 구간 판정 보고서(`compare`)가 못 하는 짝 비교입니다.

**모델을 부르지 않습니다.** `grades.jsonl`·`rule-checks.jsonl`·`records.jsonl` 만 읽습니다. 셋을 셉니다.

- 기준선 회차들과 조건 회차들의 케이스 점수를 맞댄 양측 정확 부호 검정. 정답 회수율·거짓 부재율(규칙 층의
  턴 판정, `rule-checks.jsonl`)이 주 지표이고 턴 등급 평균은 보조입니다
- 정답 회수·거짓 부재 위반과 gate 마다 턴을 맞댄 McNemar. 기준선 회차가 모두 깨끗한데 조건에서 참이 된 턴과 그 반대입니다
- 같은 기록을 두 계열 판정자로 채점한 두 폴더의 일치(gate 는 Cohen κ, 등급은 정확·±1·가중 κ)

턴 구조(왕복·거절·서버 조회·리트리버 호출)는 기록의 `metrics`·`requests`·`tool_args` 에서 셉니다.
한 폴더에 조건이 둘 이상이면 케이스가 겹쳐 맞댈 수 없어 거절합니다.
"""

import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import (
    ClaimLog,
    ClaimRecord,
    GradeLog,
    GradeRecord,
    RuleCheckLog,
    RuleCheckRecord,
)
from benchmarks.grading.models.rubric import GATES, GateAnswer
from benchmarks.grading.rule_checks import Verdict
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.measures.measure import Measure
from benchmarks.review.agreement import Agreement, measure_grade_agreement

__all__ = [
    "Better",
    "JudgeComparison",
    "McNemar",
    "SignTest",
    "TurnStructure",
    "case_claim_rates",
    "case_grades",
    "case_round_trips",
    "case_rule_rates",
    "case_unit_rates",
    "read_unit_rows",
    "compare_judges",
    "sign_test",
    "turn_mcnemar",
    "turn_rule_mcnemar",
    "turn_structure",
]

type _Turn = tuple[str, str]
"""케이스 id 와 판정 단위 id 입니다. 조건 이름은 폴더마다 달라 키에 넣지 않습니다."""

_FEW_DISCORDANT = 10
"""불일치 쌍이 이보다 적으면 McNemar 결과를 방향으로만 읽습니다(APP-764 실험 계획 4절)."""

_SERVER_PATH = "/internal/"
"""서버 대역이 받는 요청의 경로 머리입니다. provider 대역 요청과 가릅니다."""

_RETRIEVER_TOOL = "transcripts.search"

_NARROWED_RETRIEVER_TOOL = "notes.read"
"""회의 안으로 좁힌(`notes` 를 준) 전사 검색이 기록되는 이름입니다(`benchmarks/chat/run.py` 의 `_recorded_name`).

회의 분석 읽기(`meeting.summary`)도 이 이름으로 기록되므로 `notes` 인자가 있는 것만 셉니다.
"""


class Better(StrEnum):
    """지표의 좋은 방향입니다. 등급은 높을수록, 턴당 도구 왕복은 적을수록 좋습니다."""

    HIGHER = "higher"
    LOWER = "lower"

    def prefers(self, first: float, second: float) -> bool:
        """`first` 가 `second` 보다 나은 값인가입니다."""
        return first > second if self is Better.HIGHER else first < second


# 결과 값 넷은 짝 비교 명령 하나가 같이 읽고 같이 바뀌어 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class SignTest:
    wins: int
    """조건이 기준선보다 나은 케이스 수입니다. 무엇이 나은지는 지표의 `Better` 가 정합니다."""

    losses: int
    ties: int
    p: float | None
    """양측 정확 p 입니다. 비기지 않은 케이스가 없으면 해당 없음입니다."""


@dataclass(frozen=True, slots=True)
class McNemar:
    appeared: int
    """기준선 회차가 모두 깨끗한데 조건 회차 하나라도 참인 턴 수입니다."""

    disappeared: int
    """기준선 회차 하나라도 참인데 조건 회차가 모두 깨끗한 턴 수입니다."""

    p: float | None

    @property
    def direction_only(self) -> bool:
        return self.appeared + self.disappeared < _FEW_DISCORDANT


@dataclass(frozen=True, slots=True)
class JudgeComparison:
    grades: Agreement
    gates: dict[str, float | None]
    """gate 마다 Cohen κ 입니다. 해당 없음도 한 범주로 셉니다. 두 쪽 다 답한 단위가 없으면 해당 없음입니다."""


@dataclass(frozen=True, slots=True)
class TurnStructure:
    """폴더 하나의 턴 구조 합계입니다. 턴당 값은 `turns` 로 나눠 읽습니다."""

    turns: int
    metered: int
    """지표 줄이 남은 턴 수입니다. 왕복·거절은 이 턴들의 합이라 턴당 값은 이것으로 나눕니다."""

    round_trips: int
    """지표 줄의 `tool_batches` 합입니다."""

    refusals: int
    server_reads: int
    retriever_calls: int


def case_grades(folders: Sequence[Path]) -> dict[str, float]:
    """케이스마다 회차별 턴 등급 평균의 중앙값입니다. 등급이 없는 회차는 그 케이스에서 뺍니다."""
    per_run = [_case_means(_graded_records(folder)) for folder in folders]
    cases = {case for run in per_run for case in run}
    return {case: statistics.median(run[case] for run in per_run if case in run) for case in cases}


def case_round_trips(folders: Sequence[Path]) -> dict[str, float]:
    """케이스마다 회차별 턴당 도구 왕복의 중앙값입니다. 적을수록 좋아 부호 검정에 `Better.LOWER` 로 넘깁니다."""
    per_run: list[dict[str, float]] = []
    for folder in folders:
        trips: dict[str, float] = {}
        for row in ExperimentFolder(folder).rows():
            found = [_metric(turn, "tool_batches") for turn in row.get("turns", [])]
            measured = [value for value in found if value is not None]
            if row.get("ok") and measured:
                trips[row["case_id"]] = statistics.mean(measured)
        per_run.append(trips)
    cases = {case for run in per_run for case in run}
    return {case: statistics.median(run[case] for run in per_run if case in run) for case in cases}


def case_unit_rates(folders: Sequence[Path], part: str, whole: str) -> dict[str, float]:
    """회의마다 회차별 정답 대조 비율(`part`/`whole`)의 중앙값입니다.

    판정이 빠진 회차는 통째로, 분모가 0 인 회의는 그 회의만 뺍니다. 빠진 판정을 0 으로 세면 값이 꺾입니다.
    """
    per_run: list[dict[str, float]] = []
    for folder in folders:
        rows = read_unit_rows(folder)
        if any(row["missing"] for row in rows):
            continue  # 판정이 빠진 회차는 보고서처럼 통째로 판정하지 않습니다
        per_run.append({row["case_id"]: row[part] / row[whole] for row in rows if row[whole]})
    cases = {case for run in per_run for case in run}
    return {case: statistics.median(run[case] for run in per_run if case in run) for case in cases}


def case_claim_rates(
    folders: Sequence[Path], rate: Callable[[Sequence[ClaimRecord]], Measure]
) -> dict[str, float]:
    """회의마다 회차별 주장 판정 비율(`rate`)의 중앙값입니다.

    판정 빠짐이 있는 회의는 그 회차에서, 판정함이 없는 회의는 값이 없어 뺍니다. 빠진 판정을 분모에서 조용히
    빼면 남은 판정만으로 값이 부풉니다.

    Raises:
        ReportError: 조건이 둘 이상이라 회의가 겹칩니다.
    """
    per_run: list[dict[str, float]] = []
    for folder in folders:
        by_case: defaultdict[str, list[ClaimRecord]] = defaultdict(list)
        for record in _claim_records(folder):
            by_case[record.case_id].append(record)
        measured = {case: rate(records) for case, records in by_case.items()}
        per_run.append(
            {case: m.value for case, m in measured.items() if m.value is not None and not m.missing}
        )
    cases = {case for run in per_run for case in run}
    return {case: statistics.median(run[case] for run in per_run if case in run) for case in cases}


def read_unit_rows(folder: Path) -> list[dict[str, Any]]:
    path = ExperimentFolder(folder).units
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def sign_test(
    baseline: Mapping[str, float],
    candidate: Mapping[str, float],
    better: Better = Better.HIGHER,
) -> SignTest:
    """두 쪽에 다 있는 케이스를 맞댑니다. 비긴 케이스는 빼고 양측 정확 이항 검정입니다."""
    shared = baseline.keys() & candidate.keys()
    wins = sum(1 for case in shared if better.prefers(candidate[case], baseline[case]))
    losses = sum(1 for case in shared if better.prefers(baseline[case], candidate[case]))
    return SignTest(wins, losses, len(shared) - wins - losses, _two_sided(wins, losses))


def case_rule_rates(folders: Sequence[Path], rule: str, verdict: str) -> dict[str, float]:
    """케이스마다 회차별로 `rule` 을 판정한 턴 가운데 `verdict` 의 비율, 그 중앙값입니다. 미적용 턴은 뺍니다."""
    per_run: list[dict[str, float]] = []
    for folder in folders:
        found: defaultdict[str, list[bool]] = defaultdict(list)
        for record in _rule_records(folder, rule):
            found[record.case_id].append(record.verdict == verdict)
        per_run.append({case: statistics.mean(hits) for case, hits in found.items()})
    cases = {case for run in per_run for case in run}
    return {case: statistics.median(run[case] for run in per_run if case in run) for case in cases}


def turn_rule_mcnemar(baseline: Sequence[Path], candidate: Sequence[Path], rule: str) -> McNemar:
    """규칙 하나의 위반으로 턴을 맞댑니다. 판정한 회차가 없는 턴(미적용뿐)은 뺍니다."""
    return _mcnemar(_violated_turns(baseline, rule), _violated_turns(candidate, rule))


def turn_mcnemar(baseline: Sequence[Path], candidate: Sequence[Path], gate: str) -> McNemar:
    """gate 하나로 턴을 맞댑니다. 어느 쪽이든 답한 회차가 없는 턴(해당 없음·결측뿐)은 뺍니다."""
    return _mcnemar(_flagged_turns(baseline, gate), _flagged_turns(candidate, gate))


def _mcnemar(before: Mapping[_Turn, bool], after: Mapping[_Turn, bool]) -> McNemar:
    shared = before.keys() & after.keys()
    appeared = sum(1 for turn in shared if after[turn] and not before[turn])
    disappeared = sum(1 for turn in shared if before[turn] and not after[turn])
    return McNemar(appeared, disappeared, _two_sided(appeared, disappeared))


def compare_judges(first: Path, second: Path) -> JudgeComparison:
    """같은 기록을 두 판정자로 채점한 두 폴더의 일치입니다. 단위는 케이스·판정 단위로 맞댑니다."""
    left, right = _by_turn(first), _by_turn(second)
    shared = sorted(left.keys() & right.keys())
    grades = measure_grade_agreement((left[turn].grade, right[turn].grade) for turn in shared)
    gates = {
        gate: _cohen_kappa(
            (a, b)
            for turn in shared
            if (a := left[turn].gate_answer(gate)) is not None
            and (b := right[turn].gate_answer(gate)) is not None
        )
        for gate in sorted(GATES)
    }
    return JudgeComparison(grades, gates)


def turn_structure(folder: Path) -> TurnStructure:
    """성공한 케이스의 턴마다 왕복·거절·서버 조회·리트리버 호출을 더합니다."""
    turns = [
        turn for row in ExperimentFolder(folder).rows() if row.get("ok") for turn in row["turns"]
    ]
    trips = [value for turn in turns if (value := _metric(turn, "tool_batches")) is not None]
    refusals = [value for turn in turns if (value := _metric(turn, "refusals")) is not None]
    return TurnStructure(
        turns=len(turns),
        metered=len(trips),
        round_trips=sum(trips),
        refusals=sum(refusals),
        server_reads=sum(
            1
            for turn in turns
            for request in turn.get("requests", [])
            if request["path"].startswith(_SERVER_PATH)
        ),
        retriever_calls=sum(_retriever_calls(turn.get("tool_args", {})) for turn in turns),
    )


def _retriever_calls(tool_args: dict[str, list[dict[str, Any]]]) -> int:
    narrowed = tool_args.get(_NARROWED_RETRIEVER_TOOL, [])
    return len(tool_args.get(_RETRIEVER_TOOL, [])) + sum(
        1 for args in narrowed if args.get("notes")
    )


def _graded_records(folder: Path) -> tuple[GradeRecord, ...]:
    """폴더의 판정 기록입니다.

    Raises:
        ReportError: 조건이 둘 이상이라 케이스·턴이 겹칩니다.
    """
    records = GradeLog(folder).read()
    conditions = {record.condition for record in records}
    if len(conditions) > 1:
        raise ReportError(f"조건이 둘 이상인 폴더는 맞대지 않습니다: {folder} {sorted(conditions)}")
    return records


def _by_turn(folder: Path) -> dict[_Turn, GradeRecord]:
    return {(record.case_id, record.unit_id): record for record in _graded_records(folder)}


def _case_means(records: Iterable[GradeRecord]) -> dict[str, float]:
    grades: defaultdict[str, list[int]] = defaultdict(list)
    for record in records:
        if record.grade is not None:
            grades[record.case_id].append(record.grade)
    return {case: statistics.mean(values) for case, values in grades.items()}


def _flagged_turns(folders: Sequence[Path], gate: str) -> dict[_Turn, bool]:
    """턴마다 회차 하나라도 참인가입니다. 참·거짓으로 답한 회차가 하나도 없는 턴은 없습니다."""
    answers: defaultdict[_Turn, list[GateAnswer]] = defaultdict(list)
    for folder in folders:
        for turn, record in _by_turn(folder).items():
            answer = record.gate_answer(gate)
            if answer in (GateAnswer.TRUE, GateAnswer.FALSE):
                answers[turn].append(answer)
    return {turn: GateAnswer.TRUE in found for turn, found in answers.items()}


def _claim_records(folder: Path) -> tuple[ClaimRecord, ...]:
    """폴더의 주장 판정 기록입니다.

    Raises:
        ReportError: 조건이 둘 이상이라 회의가 겹칩니다.
    """
    records = ClaimLog(folder).read()
    conditions = {record.condition for record in records}
    if len(conditions) > 1:
        raise ReportError(f"조건이 둘 이상인 폴더는 맞대지 않습니다: {folder} {sorted(conditions)}")
    return records


def _rule_records(folder: Path, rule: str) -> list[RuleCheckRecord]:
    """폴더에서 `rule` 을 판정한 줄입니다. 미적용 줄은 뺍니다.

    Raises:
        ReportError: 조건이 둘 이상이라 케이스·턴이 겹칩니다.
    """
    records = [record for record in RuleCheckLog(folder).read() if record.rule == rule]
    conditions = {record.condition for record in records}
    if len(conditions) > 1:
        raise ReportError(f"조건이 둘 이상인 폴더는 맞대지 않습니다: {folder} {sorted(conditions)}")
    return [record for record in records if record.verdict != Verdict.NOT_APPLIED.value]


def _violated_turns(folders: Sequence[Path], rule: str) -> dict[_Turn, bool]:
    """턴마다 회차 하나라도 위반인가입니다."""
    violated: defaultdict[_Turn, bool] = defaultdict(bool)
    for folder in folders:
        for record in _rule_records(folder, rule):
            turn = (record.case_id, record.unit)
            violated[turn] |= record.verdict == Verdict.VIOLATION.value
    return dict(violated)


def _two_sided(first: int, second: int) -> float | None:
    """두 수가 반반에서 나왔다는 가설의 양측 정확 이항 p 입니다."""
    total = first + second
    if total == 0:
        return None
    tail: float = sum(math.comb(total, k) for k in range(min(first, second) + 1)) / 2**total
    return min(1.0, 2 * tail)


def _cohen_kappa(pairs: Iterable[tuple[GateAnswer, GateAnswer]]) -> float | None:
    """명목 범주 둘의 Cohen κ 입니다. 우연 기대 일치가 1 이면(한 범주뿐이면) 완전 일치일 때만 1 입니다."""
    listed = list(pairs)
    if not listed:
        return None
    count = len(listed)
    observed = sum(1 for a, b in listed if a is b) / count
    left, right = Counter(a for a, _ in listed), Counter(b for _, b in listed)
    expected = sum(left[c] * right[c] for c in left.keys() | right.keys()) / count**2
    if expected == 1:
        return 1.0 if observed == 1 else None
    return (observed - expected) / (1 - expected)


def _metric(turn: Mapping[str, object], name: str) -> int | None:
    """턴 지표 줄의 정수 값입니다. 지표 줄이 없거나 값이 없으면 0 이 아니라 해당 없음입니다."""
    metrics = turn.get("metrics")
    if not isinstance(metrics, Mapping):
        return None
    raw = metrics.get(name)
    return int(raw) if isinstance(raw, str) and raw.isdigit() else None
