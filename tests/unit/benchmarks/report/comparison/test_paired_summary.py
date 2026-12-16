"""회의 요약 짝 비교가 회의마다 정보 손실률·근거 없는 주장 비율을 맞대는가. 모델을 부르지 않습니다."""

from pathlib import Path

import pytest

from benchmarks.cli import main
from benchmarks.grading.grades import ClaimLog, ClaimRecord
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.comparison.paired import case_claim_rates
from benchmarks.report.measures.claim_metrics import summary_loss_rate, unsupported_claim_rate
from benchmarks.settings import BenchmarkEnv
from tests.unit.benchmarks.report.folders import make_folder

_LOCAL = BenchmarkEnv(_env_file=None, results_bucket="")
_JUDGED = "판정함"


def _label(
    case: str,
    label: str | None,
    *,
    role: str = "candidate",
    claim: str = "c1",
    outcome: str = _JUDGED,
    condition: str = "baseline",
) -> ClaimRecord:
    output = {"reason": "r", "status": _JUDGED, "label": label, "evidence_numbers": [1]}
    return ClaimRecord(
        condition,
        case,
        "summary",
        "label",
        role,
        claim,
        "주장",
        outcome,
        "r",
        output if outcome == _JUDGED else None,
        None,
        True,
    )


def _coverage(case: str, label: str, claim: str = "c1") -> ClaimRecord:
    output = {"reason": "r", "status": _JUDGED, "label": label, "sentence_numbers": [1]}
    return ClaimRecord(
        "baseline",
        case,
        "reference",
        "coverage",
        "reference",
        claim,
        "주장",
        _JUDGED,
        "r",
        output,
        None,
        None,
        True,
    )


def _claims(
    root: Path, name: str, records: list[ClaimRecord], workflow: str = "meeting_summary"
) -> Path:
    folder = make_folder(root, name, workflow=workflow)
    log = ClaimLog(folder)
    for record in records:
        log.append(record)
    return folder


def test_paired_근거_없는_주장_비율은_회의마다_판정함_가운데_근거_없음과_모순이다(
    tmp_path: Path,
) -> None:
    folder = _claims(
        tmp_path,
        "r1",
        [
            _label("m1", "근거 없음"),
            _label("m1", "인용이 뒷받침함", claim="c2"),
            _label("m1", "전사와 모순", claim="c3"),
            _label("m1", "인용이 뒷받침함", claim="c4"),
        ],
    )
    assert case_claim_rates([folder], unsupported_claim_rate) == {"m1": 0.5}


def test_paired_정보_손실률은_뒷받침된_기준_주장_가운데_포함되지_않은_비율이다(
    tmp_path: Path,
) -> None:
    records = [
        _label("m1", "인용이 뒷받침함", role="reference", claim="r1"),
        _coverage("m1", "포함됨", claim="r1"),
        _label("m1", "인용이 뒷받침함", role="reference", claim="r2"),
        _coverage("m1", "일부만 포함됨", claim="r2"),
    ]
    assert case_claim_rates([_claims(tmp_path, "r1", records)], summary_loss_rate) == {"m1": 0.5}


def test_paired_판정이_빠진_회의는_그_회차에서_뺀다(tmp_path: Path) -> None:
    first = _claims(tmp_path, "r1", [_label("m1", "근거 없음"), _label("m2", "근거 없음")])
    second = _claims(
        tmp_path,
        "r2",
        [
            _label("m1", None, outcome="판정 실패"),
            _label("m1", "인용이 뒷받침함", claim="c2"),
            _label("m2", "인용이 뒷받침함"),
        ],
    )
    assert case_claim_rates([first, second], unsupported_claim_rate) == {"m1": 1.0, "m2": 0.5}


def test_paired_판정함이_없는_회의는_값을_내지_않는다(tmp_path: Path) -> None:
    folder = _claims(tmp_path, "r1", [_label("m1", None, outcome="해당 없음")])
    assert case_claim_rates([folder], unsupported_claim_rate) == {}


def test_paired_조건이_둘인_폴더는_맞대지_않는다(tmp_path: Path) -> None:
    folder = _claims(
        tmp_path, "r1", [_label("m1", "근거 없음"), _label("m2", "근거 없음", condition="other")]
    )
    with pytest.raises(ReportError):
        case_claim_rates([folder], unsupported_claim_rate)


def test_paired_명령은_회의_요약에서_손실과_근거_없는_주장을_낸다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _claims(tmp_path, "b1", [_label("m1", "근거 없음")])
    candidate = _claims(tmp_path, "c1", [_label("m1", "인용이 뒷받침함")])
    code = main(["paired", "--baseline", str(baseline), "--candidate", str(candidate)], env=_LOCAL)
    out = capsys.readouterr().out
    assert (code, "| 회의 근거 없는 주장 비율 | 1 | 0 |" in out, "| 회의 정보 손실률 |" in out) == (
        0,
        True,
        True,
    )


def test_paired_회의_요약이_아닌_폴더가_섞이면_멈춘다(tmp_path: Path) -> None:
    summary = _claims(tmp_path, "b1", [_label("m1", "근거 없음")])
    chat = _claims(tmp_path, "c1", [_label("m1", "근거 없음")], workflow="chat")
    code = main(["paired", "--baseline", str(summary), "--candidate", str(chat)], env=_LOCAL)
    assert code == 2


def test_paired_주장_판정이_없는_회의_요약_폴더는_멈춘다(tmp_path: Path) -> None:
    graded = _claims(tmp_path, "b1", [_label("m1", "근거 없음")])
    bare = make_folder(tmp_path, "c1", workflow="meeting_summary")
    code = main(["paired", "--baseline", str(graded), "--candidate", str(bare)], env=_LOCAL)
    assert code == 2
