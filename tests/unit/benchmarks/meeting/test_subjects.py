from benchmarks.meeting.subjects import summary_subjects
from tests.unit.benchmarks.meeting.checks.rows import (
    ACTION,
    CASE,
    DECISION,
    failed,
    row,
    section,
    summary,
)


def test_실패한_영역은_판정_단위를_내지_않는다() -> None:
    assert summary_subjects(failed("SUMMARY"), CASE) == ()


def test_요약_안건_문장마다_판정_단위_하나를_낸다() -> None:
    given = row(summary_result=summary([section(1, DECISION, ACTION)], mentioned=(DECISION,)))
    assert [s.unit_id for s in summary_subjects(given, CASE)] == ["sentence-1-1"]
