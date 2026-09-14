"""과금되는 명령이 승인 없이 뜨지 않는지 봅니다. 판정자까지 가기 전에 멈춰 돈이 안 듭니다."""

from pathlib import Path

from benchmarks.cli import _grade_exit_code, main
from benchmarks.grading.run import GradingOutcome
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder


def _grade(tmp_path: Path, *extra: str) -> int:
    folder = str(tmp_path / "없는-폴더")
    ledger = str(tmp_path / "ledger.jsonl")
    return main(["grade", folder, "--max-usd", "1", "--ledger", ledger, *extra])


def test_승인_없이_채점은_안_뜬다(tmp_path: Path) -> None:
    assert _grade(tmp_path) == 2


def test_단가표에_없는_판정자_모델이면_채점이_안_뜬다(tmp_path: Path) -> None:
    assert _grade(tmp_path, "--paid", "--judge-model", "없는/모델") == 2


def test_판정한_단위가_없으면_채점은_실패로_끝난다() -> None:
    assert _grade_exit_code(GradingOutcome(graded=0, missing=18, stopped_by="")) == 1


def test_결측이_일부면_채점은_성공으로_끝난다() -> None:
    assert _grade_exit_code(GradingOutcome(graded=17, missing=1, stopped_by="")) == 0


def test_판정_대상이_없어도_채점은_실패로_끝난다() -> None:
    assert _grade_exit_code(GradingOutcome(graded=0, missing=0, stopped_by="")) == 1


def test_보고서를_못_만들면_같은_이름의_앞_보고서를_지운다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "e1", mode="replay")
    candidate = make_folder(tmp_path, "e2", mode="record")
    stale = candidate / f"report-{baseline.name}.md"
    stale.write_text("앞 보고서", encoding="utf-8")
    main(["report", str(baseline), str(candidate), "--datasets", str(DATASETS)])
    assert not stale.exists()
