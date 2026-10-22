"""여러 결과 폴더를 케이스·턴으로 맞대어 셉니다. 모델을 부르지 않습니다."""

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.cli import main
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog, GradeRecord, RuleCheckLog, RuleCheckRecord
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.comparison.paired import (
    Better,
    case_grades,
    case_round_trips,
    case_rule_rates,
    case_unit_rates,
    compare_judges,
    sign_test,
    turn_mcnemar,
    turn_rule_mcnemar,
    turn_structure,
)
from benchmarks.settings import BenchmarkEnv

GATE = "stale_as_current"
_LOCAL = BenchmarkEnv(_env_file=None, results_bucket="")


def _folder(
    root: Path, name: str, grades: dict[str, tuple[int, ...]], gate: dict[str, str] | None = None
) -> Path:
    """케이스마다 턴 등급을 적은 폴더입니다. `gate` 는 케이스마다 모든 턴의 판 혼합 답입니다."""
    folder = root / name
    folder.mkdir()
    log = GradeLog(folder)
    for case, turns in grades.items():
        for index, grade in enumerate(turns, 1):
            answer = (gate or {}).get(case)
            log.append(
                GradeRecord(
                    "c",
                    case,
                    f"turn-{index}",
                    "chat-turn",
                    grade,
                    "없음",
                    "",
                    stale_as_current=answer,
                )
            )
    return folder


def _records(root: Path, name: str, turns: list[dict[str, Any]]) -> Path:
    folder = root / name
    folder.mkdir()
    row = {"condition": "c", "case_id": "a", "ok": True, "turns": turns}
    ExperimentFolder(folder).records.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return folder


def _ruled(
    root: Path, name: str, verdicts: dict[str, tuple[str, ...]], rule: str = "recall"
) -> Path:
    """케이스마다 턴의 규칙 판정을 적은 폴더입니다."""
    folder = root / name
    folder.mkdir()
    ExperimentFolder(folder).records.write_text("", encoding="utf-8")
    log = RuleCheckLog(folder)
    for case, turns in verdicts.items():
        for index, verdict in enumerate(turns, 1):
            log.append(RuleCheckRecord("c", case, rule, f"turn-{index}", verdict, "", False))
    return folder


def test_케이스_정답_회수율은_판정한_턴_가운데_회수한_비율의_회차_중앙값이다(
    tmp_path: Path,
) -> None:
    runs = [
        _ruled(tmp_path, "r1", {"a": ("satisfied", "violation")}),
        _ruled(tmp_path, "r2", {"a": ("satisfied", "not_applied")}),
        _ruled(tmp_path, "r3", {"a": ("violation", "violation")}),
    ]
    assert case_rule_rates(runs, "recall", "satisfied") == {"a": 0.5}


def test_정답을_놓친_턴이_조건에서_사라지면_McNemar_가_센다(tmp_path: Path) -> None:
    baseline = [_ruled(tmp_path, "b1", {"a": ("violation",), "b": ("satisfied",)})]
    candidate = [_ruled(tmp_path, "c1", {"a": ("satisfied",), "b": ("satisfied",)})]
    result = turn_rule_mcnemar(baseline, candidate, "recall")
    assert (result.appeared, result.disappeared) == (0, 1)


def test_규칙_McNemar_는_미적용_턴을_뺀다(tmp_path: Path) -> None:
    baseline = [_ruled(tmp_path, "b1", {"a": ("not_applied",)})]
    candidate = [_ruled(tmp_path, "c1", {"a": ("violation",)})]
    assert turn_rule_mcnemar(baseline, candidate, "recall").appeared == 0


def test_짝_비교_명령은_정답_회수를_등급보다_앞에_낸다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _ruled(tmp_path, "b1", {"a": ("violation",)})
    candidate = _ruled(tmp_path, "c1", {"a": ("satisfied",)})
    main(["paired", "--baseline", str(baseline), "--candidate", str(candidate)], env=_LOCAL)
    out = capsys.readouterr().out
    assert out.index("| 케이스 정답 회수율 | 1 | 0 |") < out.index("케이스 등급")


def test_케이스_점수는_회차별_턴_평균의_중앙값이다(tmp_path: Path) -> None:
    runs = [
        _folder(tmp_path, "r1", {"a": (5, 3)}),
        _folder(tmp_path, "r2", {"a": (2, 2)}),
        _folder(tmp_path, "r3", {"a": (5, 5)}),
    ]
    assert case_grades(runs) == {"a": 4.0}


def test_조건이_둘인_폴더는_맞대지_않는다(tmp_path: Path) -> None:
    folder = _folder(tmp_path, "r1", {"a": (5,)})
    GradeLog(folder).append(GradeRecord("other", "a", "turn-1", "chat-turn", 4, "없음", ""))
    with pytest.raises(ReportError):
        case_grades([folder])


def test_부호_검정은_비긴_케이스를_뺀다() -> None:
    result = sign_test({"a": 3.0, "b": 3.0, "c": 3.0}, {"a": 4.0, "b": 4.0, "c": 3.0})
    assert (result.wins, result.losses, result.ties) == (2, 0, 1)


def test_여덟_케이스가_모두_나아지면_양측_p_는_0_0078_이다() -> None:
    baseline = {str(n): 3.0 for n in range(8)}
    result = sign_test(baseline, dict.fromkeys(baseline, 4.0))
    assert result.p == pytest.approx(0.0078125)


def test_적을수록_좋은_지표는_조건_값이_크면_기준선_우세다() -> None:
    result = sign_test({"a": 1.0}, {"a": 2.0}, Better.LOWER)
    assert (result.wins, result.losses) == (0, 1)


def test_맞댈_케이스가_없으면_p_가_없다() -> None:
    assert sign_test({"a": 3.0}, {"a": 3.0}).p is None


def test_기준선_회차가_모두_깨끗한데_조건에서_참이_된_턴을_센다(tmp_path: Path) -> None:
    baseline = [
        _folder(tmp_path, f"b{n}", {"a": (5,), "b": (5,)}, {"a": "거짓", "b": "참"})
        for n in range(2)
    ]
    candidate = [_folder(tmp_path, "c1", {"a": (5,), "b": (5,)}, {"a": "참", "b": "거짓"})]
    result = turn_mcnemar(baseline, candidate, GATE)
    assert (result.appeared, result.disappeared) == (1, 1)


def test_해당_없음인_턴은_McNemar_에서_뺀다(tmp_path: Path) -> None:
    baseline = [_folder(tmp_path, "b1", {"a": (5,)}, {"a": "해당 없음"})]
    candidate = [_folder(tmp_path, "c1", {"a": (5,)}, {"a": "참"})]
    assert turn_mcnemar(baseline, candidate, GATE).appeared == 0


def test_불일치가_열_쌍_미만이면_방향만이다(tmp_path: Path) -> None:
    baseline = [_folder(tmp_path, "b1", {"a": (5,)}, {"a": "거짓"})]
    candidate = [_folder(tmp_path, "c1", {"a": (5,)}, {"a": "참"})]
    assert turn_mcnemar(baseline, candidate, GATE).direction_only


def test_두_계열의_gate_κ_는_완전히_같으면_1_이다(tmp_path: Path) -> None:
    answers = {"a": "참", "b": "거짓", "c": "해당 없음"}
    first = _folder(tmp_path, "j1", {"a": (5,), "b": (4,), "c": (3,)}, answers)
    second = _folder(tmp_path, "j2", {"a": (5,), "b": (4,), "c": (3,)}, answers)
    assert compare_judges(first, second).gates[GATE] == 1.0


def test_두_계열의_등급은_한_등급_차이까지_일치로_센다(tmp_path: Path) -> None:
    first = _folder(tmp_path, "j1", {"a": (5,), "b": (4,)})
    second = _folder(tmp_path, "j2", {"a": (4,), "b": (2,)})
    assert compare_judges(first, second).grades.within_one == 0.5


def test_턴_구조는_서버_조회만_센다(tmp_path: Path) -> None:
    requests = [
        {"method": "GET", "path": "/internal/v1/notes/n1/context", "query": {}, "status": 200},
        {"method": "GET", "path": "/repos/o/r/issues", "query": {}, "status": 200},
    ]
    folder = _records(tmp_path, "r1", [{"requests": requests, "tool_args": {}, "metrics": None}])
    assert turn_structure(folder).server_reads == 1


def test_턴_구조는_검색_도구_호출을_리트리버_호출로_센다(tmp_path: Path) -> None:
    turn: dict[str, Any] = {
        "requests": [],
        "tool_args": {"transcripts.search": [{}, {}]},
        "metrics": None,
    }
    assert turn_structure(_records(tmp_path, "r1", [turn])).retriever_calls == 2


def test_턴_구조는_지표_줄의_왕복을_더한다(tmp_path: Path) -> None:
    turns = [
        {"requests": [], "tool_args": {}, "metrics": {"tool_batches": "2", "refusals": "0"}},
        {"requests": [], "tool_args": {}, "metrics": {"tool_batches": "1", "refusals": "1"}},
    ]
    assert turn_structure(_records(tmp_path, "r1", turns)).round_trips == 3


def test_지표_줄이_없는_턴은_왕복_평균에_0_으로_들지_않는다(tmp_path: Path) -> None:
    turns: list[dict[str, Any]] = [
        {"requests": [], "tool_args": {}, "metrics": {"tool_batches": "2"}},
        {"requests": [], "tool_args": {}, "metrics": None},
    ]
    assert case_round_trips([_records(tmp_path, "r1", turns)]) == {"a": 2.0}


def test_짝_비교_명령은_조건이_둘인_폴더에서_traceback_대신_exit_2(tmp_path: Path) -> None:
    folder = _folder(tmp_path, "r1", {"a": (5,)})
    GradeLog(folder).append(GradeRecord("other", "a", "turn-1", "chat-turn", 4, "없음", ""))
    code = main(["paired", "--baseline", str(folder), "--candidate", str(folder)], env=_LOCAL)
    assert code == 2


def test_짝_비교_명령은_표를_낸다(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    baseline = _records(tmp_path, "b1", [{"requests": [], "tool_args": {}, "metrics": None}])
    candidate = _records(tmp_path, "c1", [{"requests": [], "tool_args": {}, "metrics": None}])
    main(["paired", "--baseline", str(baseline), "--candidate", str(candidate)], env=_LOCAL)
    assert "케이스 등급" in capsys.readouterr().out


def test_짝_비교_명령은_조건의_왕복이_많으면_기준선_우세로_센다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def trips(value: str) -> list[dict[str, Any]]:
        return [{"requests": [], "tool_args": {}, "metrics": {"tool_batches": value}}]

    baseline = _records(tmp_path, "b1", trips("1"))
    candidate = _records(tmp_path, "c1", trips("3"))
    main(["paired", "--baseline", str(baseline), "--candidate", str(candidate)], env=_LOCAL)
    assert "| 턴당 도구 왕복 | 0 | 1 | 0 |" in capsys.readouterr().out


def test_턴_구조는_회의_안으로_좁힌_검색도_리트리버_호출로_센다(tmp_path: Path) -> None:
    """`notes` 를 준 전사 검색은 기록에서 `notes.read` 가 됩니다. 회의 분석 읽기(`note`)는 세지 않습니다."""
    narrowed = {"notes": ["N1"], "query": "결제"}
    turn: dict[str, Any] = {
        "requests": [],
        "tool_args": {"transcripts.search": [{}], "notes.read": [narrowed, {"note": "N1"}]},
        "metrics": None,
    }
    assert turn_structure(_records(tmp_path, "r1", [turn])).retriever_calls == 2


def _units(
    root: Path, name: str, rows: dict[str, tuple[int, int, int]], version: str = "gold-v1"
) -> Path:
    """회의마다 (핵심 담김, 핵심 수, 판정 빠짐) 을 적은 정답 대조 폴더입니다."""
    folder = root / name
    folder.mkdir()
    ExperimentFolder(folder).units.write_text(
        "".join(
            json.dumps(
                {
                    "case_id": case,
                    "gold_version": version,
                    "core_covered": hit,
                    "core_total": total,
                    "missing": missing,
                }
            )
            + "\n"
            for case, (hit, total, missing) in rows.items()
        ),
        encoding="utf-8",
    )
    return folder


def test_회의_핵심_회수율은_회차별_값의_중앙값이다(tmp_path: Path) -> None:
    runs = [_units(tmp_path, f"r{n}", {"m1": (hit, 4, 0)}) for n, hit in enumerate((1, 2, 4))]

    assert case_unit_rates(runs, "core_covered", "core_total") == {"m1": 0.5}


def test_판정이_빠진_회차는_다른_회의까지_통째로_뺀다(tmp_path: Path) -> None:
    runs = [
        _units(tmp_path, "r1", {"m1": (1, 4, 0), "m2": (1, 4, 0)}),
        _units(tmp_path, "r2", {"m1": (4, 4, 0), "m2": (4, 4, 1)}),
    ]

    assert case_unit_rates(runs, "core_covered", "core_total") == {"m1": 0.25, "m2": 0.25}


def test_핵심_단위가_없는_회차는_그_회의에서_뺀다(tmp_path: Path) -> None:
    runs = [_units(tmp_path, "r1", {"m1": (1, 4, 0)}), _units(tmp_path, "r2", {"m1": (0, 0, 0)})]

    assert case_unit_rates(runs, "core_covered", "core_total") == {"m1": 0.25}


def test_정답_대조가_없는_폴더가_섞이면_옛_표로_넘어가지_않고_멈춘다(tmp_path: Path) -> None:
    with_units = _units(tmp_path, "r1", {"m1": (1, 4, 0)})
    without = tmp_path / "r2"
    without.mkdir()

    code = main(["paired", "--baseline", str(with_units), "--candidate", str(without)], env=_LOCAL)

    assert code == 2


def test_정답_버전이_다른_실행끼리는_비교하지_않는다(tmp_path: Path) -> None:
    first = _units(tmp_path, "r1", {"m1": (1, 4, 0)})
    second = _units(tmp_path, "r2", {"m1": (1, 4, 0)}, version="gold-v2")

    code = main(["paired", "--baseline", str(first), "--candidate", str(second)], env=_LOCAL)

    assert code == 2
