import json
from dataclasses import replace
from pathlib import Path

import pytest

from benchmarks.report.comparison.compare import Report, ReportError, compare
from benchmarks.report.comparison.markdown import render_markdown
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder

MINIMUM_SAMPLES = 100
"""폴더 도우미가 만드는 관측 수(1·2·100)에 맞춘 표본 하한입니다."""


def _pair(tmp_path: Path) -> tuple[Path, Path]:
    return (
        make_folder(tmp_path, "e1", grades=(5, 4, 3)),
        make_folder(tmp_path, "e2", grades=(5, 3, 3)),
    )


def test_같은_폴더로_두_번_만든_보고서가_같다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    once = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    twice = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    assert once == twice


def test_재생과_녹음을_같은_표에_넣으면_거절한다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "e1", mode="replay")
    candidate = make_folder(tmp_path, "e2", mode="record")
    with pytest.raises(ReportError, match="재생"):
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)


def test_표본_하한_아래는_구간을_안_적용한다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    assert (
        next(line for line in report.lines if line.candidate.name == "실패율").verdict
        == "표본 부족"
    )


def _caution(report: Report, name: str) -> Report:
    """표본 하한을 넘는 폴더를 손으로 만들기 무거워, 판정 한 줄을 주의로 바꿔 해석 규칙만 봅니다."""
    lines = tuple(
        replace(line, verdict="주의") if line.candidate.name == name else line
        for line in report.lines
    )
    return replace(report, lines=lines)


def test_주의_구간에_해석이_없으면_미해석이다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    report = _caution(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES), "실패율"
    )
    assert "실패율" in report.uninterpreted_measures


def test_해석을_적으면_미해석이_아니다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    built = compare(
        baseline, candidate, DATASETS, notes={"실패율": "원인"}, minimum_samples=MINIMUM_SAMPLES
    )
    assert _caution(built, "실패율").uninterpreted_measures == ()


def test_실행_안_한_자리가_사유와_함께_나온다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    markdown = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    assert "| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다." in markdown


def test_사전등록한_구간_파일이_없으면_거절한다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "e1")
    candidate = make_folder(tmp_path, "e2", bands="missing-bands.yaml", bands_reason="시험")
    with pytest.raises(ReportError, match="구간 파일"):
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)


def test_보고서_머리에_구간과_판정자_검증_상태가_나온다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    markdown = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    assert "구간 `bands-initial.yaml` · 판정자 검증 안 함" in markdown


def test_상대_구간은_기준선이_표본_하한_아래면_적용하지_않는다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "e1", usage={"input_tokens": 200}, actual=2)
    candidate = make_folder(tmp_path, "e2", usage={"input_tokens": 10000}, actual=100)
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    verdict = next(
        line.verdict for line in report.lines if line.candidate.name == "케이스당 입력 토큰"
    )
    assert verdict == "표본 부족"


def test_판정자_검증_절에_주입별_못_잡음이_나온다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    injection = {
        "name": "근거 밖 서술 덧붙이기",
        "units": 2,
        "baseline_mean": 5.0,
        "injected_mean": 5.0,
        "verdict": "못 잡음",
        "reason": "",
    }
    check = {"state": "미검증", "judge_model": "j", "noise_floor": 0.0, "injections": [injection]}
    (candidate / "verification.json").write_text(
        json.dumps(check, ensure_ascii=False), encoding="utf-8"
    )
    markdown = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    assert "| 근거 밖 서술 덧붙이기 | 2 | 5.00 | 5.00 | 못 잡음 |" in markdown


def test_부분_검증이면_채택_판단에서_뺄_지표가_나온다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    failed = {"kind": "주입 반응", "status": "실패", "detail": "근거 밖 서술 덧붙이기"}
    check = {"state": "부분 검증", "judge_model": "j", "checks": [failed], "injections": []}
    (candidate / "verification.json").write_text(
        json.dumps(check, ensure_ascii=False), encoding="utf-8"
    )
    markdown = render_markdown(
        compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    )
    assert "채택 판단에서 뺄 지표: 채택률, 등급 평균" in markdown


def test_부분_검증이면_판정자_지표를_관측_표에서_뺀다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    check = {"state": "부분 검증", "judge_model": "j", "checks": [], "injections": []}
    (candidate / "verification.json").write_text(
        json.dumps(check, ensure_ascii=False), encoding="utf-8"
    )
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    names = {line.candidate.name for line in report.lines}
    assert "채택률" not in names
    assert "실패율" in names


def test_검증됨이면_판정자_지표를_관측_표에_싣는다(tmp_path: Path) -> None:
    baseline, candidate = _pair(tmp_path)
    (candidate / "verification.json").write_text('{"state": "검증됨"}', encoding="utf-8")
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    assert "채택률" in {line.candidate.name for line in report.lines}


def test_캐시_읽기_비율은_케이스가_표본_하한_아래면_구간을_안_적용한다(tmp_path: Path) -> None:
    usage = {"input_tokens": 1000, "cache_read_tokens": 800}
    baseline = make_folder(tmp_path, "e1", usage=usage, actual=1)
    candidate = make_folder(tmp_path, "e2", usage=usage, actual=1)
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=MINIMUM_SAMPLES)
    verdict = next(line.verdict for line in report.lines if line.candidate.name == "캐시 읽기 비율")
    assert verdict == "표본 부족"
