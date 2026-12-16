"""짝 비교 명령입니다. 기준선·조건 회차 여럿을 케이스·턴으로 맞대고, 두 계열 판정자의 일치를 셉니다."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from benchmarks.chat.answers import FALSE_ABSENCE, RECALL
from benchmarks.experiment.definition import Workflow, load_experiment
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.models.rubric import GATES
from benchmarks.grading.rule_checks import Verdict
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.comparison.paired import (
    Better,
    McNemar,
    SignTest,
    TurnStructure,
    case_claim_rates,
    case_grades,
    case_round_trips,
    case_rule_rates,
    case_unit_rates,
    compare_judges,
    read_unit_rows,
    sign_test,
    turn_mcnemar,
    turn_rule_mcnemar,
    turn_structure,
)
from benchmarks.report.measures.claim_metrics import summary_loss_rate, unsupported_claim_rate
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import ResultArchive


def add_paired(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--baseline", type=Path, nargs="+", required=True, help="기준선 회차 폴더들"
    )
    parser.add_argument("--candidate", type=Path, nargs="+", required=True, help="조건 회차 폴더들")
    parser.set_defaults(handler=paired)


def add_judge_agreement(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("first", type=Path, help="한 계열 판정자로 채점한 폴더")
    parser.add_argument("second", type=Path, help="같은 기록을 다른 계열 판정자로 채점한 폴더")
    parser.set_defaults(handler=judge_agreement)


def paired(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    try:
        lines = _paired_lines(args.baseline, args.candidate)
    except (OSError, ValueError, ReportError) as error:
        print(error)
        return 2
    print("\n".join(lines))
    return 0


def judge_agreement(
    args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive
) -> int:
    try:
        result = compare_judges(args.first, args.second)
    except (OSError, ValueError, ReportError) as error:
        print(error)
        return 2
    grades = result.grades
    print("| 칸 | 값 |\n|---|---|")
    print(f"| 등급 단위 | {grades.samples} (결측 {grades.missing}) |")
    print(f"| 등급 정확 일치 | {_number(grades.exact)} |")
    print(f"| 등급 ±1 일치 | {_number(grades.within_one)} |")
    print(f"| 등급 가중 κ | {_number(grades.weighted_kappa)} |")
    for gate, kappa in result.gates.items():
        print(f"| {gate} κ | {_number(kappa)} |")
    return 0


def _paired_lines(baseline: Sequence[Path], candidate: Sequence[Path]) -> list[str]:
    """정답 회수·거짓 부재가 주 지표라 앞에 두고, 등급은 보조로 뒤에 둡니다."""
    folders = (*baseline, *candidate)
    summaries = [folder for folder in folders if _is_meeting_summary(folder)]
    if summaries and len(summaries) < len(folders):
        others = ", ".join(folder.name for folder in folders if folder not in summaries)
        raise ReportError(f"회의 요약이 아닌 폴더가 섞였습니다: {others}")
    if summaries:
        return _summary_lines(baseline, candidate)
    matched = [folder for folder in folders if ExperimentFolder(folder).units.is_file()]
    if matched and len(matched) < len(folders):
        missing = ", ".join(folder.name for folder in folders if folder not in matched)
        raise ReportError(f"정답 대조가 없는 폴더가 섞였습니다. 다시 채점합니다: {missing}")
    if matched:
        versions = {row["gold_version"] for folder in folders for row in read_unit_rows(folder)}
        if len(versions) > 1:
            raise ReportError(f"정답 버전이 다른 실행끼리는 비교하지 않습니다: {sorted(versions)}")
        return _live_lines(baseline, candidate)
    satisfied, violation = Verdict.SATISFIED.value, Verdict.VIOLATION.value
    recall = sign_test(
        case_rule_rates(baseline, RECALL, satisfied), case_rule_rates(candidate, RECALL, satisfied)
    )
    absence = sign_test(
        case_rule_rates(baseline, FALSE_ABSENCE, violation),
        case_rule_rates(candidate, FALSE_ABSENCE, violation),
        Better.LOWER,
    )
    grades = sign_test(case_grades(baseline), case_grades(candidate))
    trips = sign_test(case_round_trips(baseline), case_round_trips(candidate), Better.LOWER)
    return [
        "| 지표 | 조건 우세 | 기준선 우세 | 비김·뺌 | 양측 p |",
        "|---|---|---|---|---|",
        _sign_line("케이스 정답 회수율", recall),
        _sign_line("케이스 거짓 부재율", absence),
        _mcnemar_line("정답 놓침", turn_rule_mcnemar(baseline, candidate, RECALL)),
        _mcnemar_line("거짓 부재", turn_rule_mcnemar(baseline, candidate, FALSE_ABSENCE)),
        _sign_line("케이스 등급(보조)", grades),
        _sign_line("턴당 도구 왕복", trips),
        *(_mcnemar_line(gate, turn_mcnemar(baseline, candidate, gate)) for gate in sorted(GATES)),
        "",
        "| 폴더 | 턴 | 지표 턴 | 왕복/턴 | 거절/턴 | 서버 조회/턴 | 리트리버/턴 |",
        "|---|---|---|---|---|---|---|",
        *(_structure_line(folder, turn_structure(folder)) for folder in (*baseline, *candidate)),
    ]


def _live_lines(baseline: Sequence[Path], candidate: Sequence[Path]) -> list[str]:
    """실시간 정답 대조의 두 주 지표와 보조 등급입니다. 케이스는 회의입니다."""
    core = sign_test(
        case_unit_rates(baseline, "core_covered", "core_total"),
        case_unit_rates(candidate, "core_covered", "core_total"),
    )
    wrong = sign_test(
        case_unit_rates(baseline, "wrong", "proposals"),
        case_unit_rates(candidate, "wrong", "proposals"),
        Better.LOWER,
    )
    grades = sign_test(case_grades(baseline), case_grades(candidate))
    return [
        "| 지표 | 조건 우세 | 기준선 우세 | 비김·뺌 | 양측 p |",
        "|---|---|---|---|---|",
        _sign_line("회의 핵심 회수율", core),
        _sign_line("회의 틀린 명제 비율", wrong),
        _sign_line("회의 등급(보조)", grades),
    ]


def _summary_lines(baseline: Sequence[Path], candidate: Sequence[Path]) -> list[str]:
    """회의 요약의 두 주 지표(정보 손실·근거 없는 주장)와 보조 등급입니다. 케이스는 회의이고 둘 다 낮을수록 좋습니다."""
    unjudged = [f.name for f in (*baseline, *candidate) if not ExperimentFolder(f).claims.is_file()]
    if unjudged:
        raise ReportError(
            f"주장 판정이 없는 폴더가 섞였습니다. 다시 채점합니다: {', '.join(unjudged)}"
        )
    loss = sign_test(
        case_claim_rates(baseline, summary_loss_rate),
        case_claim_rates(candidate, summary_loss_rate),
        Better.LOWER,
    )
    unsupported = sign_test(
        case_claim_rates(baseline, unsupported_claim_rate),
        case_claim_rates(candidate, unsupported_claim_rate),
        Better.LOWER,
    )
    grades = sign_test(case_grades(baseline), case_grades(candidate))
    return [
        "| 지표 | 조건 우세 | 기준선 우세 | 비김·뺌 | 양측 p |",
        "|---|---|---|---|---|",
        _sign_line("회의 정보 손실률", loss),
        _sign_line("회의 근거 없는 주장 비율", unsupported),
        _sign_line("회의 등급(보조)", grades),
    ]


def _is_meeting_summary(folder: Path) -> bool:
    """정의 스냅숏이 없는 폴더(손으로 모은 기록)는 회의 요약으로 보지 않습니다."""
    definition = ExperimentFolder(folder).definition
    return definition.is_file() and load_experiment(definition).workflow is Workflow.MEETING_SUMMARY


def _sign_line(name: str, result: SignTest) -> str:
    return f"| {name} | {result.wins} | {result.losses} | {result.ties} | {_number(result.p)} |"


def _mcnemar_line(gate: str, result: McNemar) -> str:
    """조건에서 참(위반)이 된 턴이 나빠진 쪽이라 기준선 우세 칸에 둡니다."""
    note = " (방향만)" if result.direction_only else ""
    return (
        f"| {gate} 턴 McNemar{note} | {result.disappeared} | {result.appeared} | - "
        f"| {_number(result.p)} |"
    )


def _structure_line(folder: Path, found: TurnStructure) -> str:
    return (
        f"| {folder.name} | {found.turns} | {found.metered} "
        f"| {_ratio(found.round_trips, found.metered)} | {_ratio(found.refusals, found.metered)} "
        f"| {_ratio(found.server_reads, found.turns)} "
        f"| {_ratio(found.retriever_calls, found.turns)} |"
    )


def _ratio(total: int, count: int) -> str:
    return _number(total / count if count else None)


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"
