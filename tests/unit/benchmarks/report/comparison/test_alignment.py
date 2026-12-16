"""커밋이 다른 두 결과를 나란히 놓아도 되는지와 무엇이 달랐는지를 봅니다. 폴더 없이 기록만 씁니다."""

from dataclasses import replace

import pytest

from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.report.comparison.alignment import align_records
from benchmarks.report.comparison.compare import ReportError

_BASELINE = ExperimentRecord(
    "live-prompt",
    1,
    "baseline",
    "live",
    "prompt",
    "synthetic-meetings-2",
    "replay",
    2,
    code_rev="a" * 40,
    dataset_fingerprint="f" * 64,
    policy_hashes={"baseline": "p1"},
    prompt_hashes={"baseline": {"live/context": "h1"}},
)


def test_데이터셋_지문이_다른_두_결과는_비교하지_않는다() -> None:
    candidate = replace(_BASELINE, dataset_fingerprint="e" * 64)
    with pytest.raises(ReportError, match="데이터셋 지문"):
        align_records(_BASELINE, candidate)


def test_자리가_다른_두_결과는_비교하지_않는다() -> None:
    with pytest.raises(ReportError, match="자리"):
        align_records(_BASELINE, replace(_BASELINE, workflow="chat"))


def test_선언한_기준선_자리와_후보_자리가_달라도_비교한다() -> None:
    candidate = replace(_BASELINE, workflow="summary_loss")
    assert align_records(_BASELINE, candidate, baseline_workflow="live").dataset_fingerprint


def test_재생과_게이트웨이_결과는_비교하지_않는다() -> None:
    with pytest.raises(ReportError, match="재생"):
        align_records(_BASELINE, replace(_BASELINE, mode="record"))


def test_선언한_변수_밖의_차이를_표시한다() -> None:
    candidate = replace(_BASELINE, policy_hashes={"candidate": "p2"})
    undeclared = {
        difference.field
        for difference in align_records(_BASELINE, candidate).undeclared_differences
    }
    assert "policy_hashes" in undeclared


def test_구조_변수는_정책_지문_차이를_선언한_차이로_센다() -> None:
    candidate = replace(_BASELINE, variable="structure", policy_hashes={"candidate": "p2"})
    assert align_records(_BASELINE, candidate).undeclared_differences == ()


def test_구조_변수도_프롬프트_차이는_선언_밖이다() -> None:
    candidate = replace(
        _BASELINE, variable="structure", prompt_hashes={"candidate": {"live/context": "h2"}}
    )
    assert align_records(_BASELINE, candidate).undeclared_differences != ()


def test_검색_대역이_다른_두_결과는_선언_밖_차이로_표시한다() -> None:
    candidate = replace(_BASELINE, search_double="lexical-ngram-v1")
    fields = [each.field for each in align_records(_BASELINE, candidate).undeclared_differences]
    assert fields == ["search_double"]


def test_색인이_다른_두_결과는_선언_밖_차이로_표시한다() -> None:
    candidate = replace(_BASELINE, search_index={"candidate": {"fingerprint": "f2"}})
    fields = [each.field for each in align_records(_BASELINE, candidate).undeclared_differences]
    assert fields == ["search_index"]


def test_구독_학생의_모델이_다르면_차이로_나온다() -> None:
    luna = replace(_BASELINE, student="codex:gpt-6-luna")
    sol = replace(_BASELINE, student="codex:gpt-6-sol")
    fields = [difference.field for difference in align_records(luna, sol).differences]
    assert "student" in fields
