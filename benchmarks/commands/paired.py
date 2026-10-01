"""짝 비교 명령입니다. 기준선·조건 회차 여럿을 케이스·턴으로 맞대고, 두 계열 판정자의 일치를 셉니다."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from benchmarks.grading.models.rubric import GATES
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.comparison.paired import (
    Better,
    McNemar,
    SignTest,
    TurnStructure,
    case_grades,
    case_round_trips,
    compare_judges,
    sign_test,
    turn_mcnemar,
    turn_structure,
)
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
    grades = sign_test(case_grades(baseline), case_grades(candidate))
    trips = sign_test(case_round_trips(baseline), case_round_trips(candidate), Better.LOWER)
    return [
        "| 지표 | 조건 우세 | 기준선 우세 | 비김·뺌 | 양측 p |",
        "|---|---|---|---|---|",
        _sign_line("케이스 등급", grades),
        _sign_line("턴당 도구 왕복", trips),
        *(_mcnemar_line(gate, turn_mcnemar(baseline, candidate, gate)) for gate in sorted(GATES)),
        "",
        "| 폴더 | 턴 | 지표 턴 | 왕복/턴 | 거절/턴 | 서버 조회/턴 | 리트리버/턴 |",
        "|---|---|---|---|---|---|---|",
        *(_structure_line(folder, turn_structure(folder)) for folder in (*baseline, *candidate)),
    ]


def _sign_line(name: str, result: SignTest) -> str:
    return f"| {name} | {result.wins} | {result.losses} | {result.ties} | {_number(result.p)} |"


def _mcnemar_line(gate: str, result: McNemar) -> str:
    """조건에서 참이 된 턴이 나빠진 쪽이라 기준선 우세 칸에 둡니다."""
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
