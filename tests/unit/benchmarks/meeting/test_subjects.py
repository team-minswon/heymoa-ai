from benchmarks.meeting.claims import summary_statements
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


def test_새_정리와_안건_핵심도_판정에서_빠지지_않습니다() -> None:
    section_value = section(1, DECISION, ACTION) | {"summary": "안건 핵심입니다."}
    value = summary([section_value], headline="배포 일정") | {"abstract": "회의 정리입니다."}
    given = row(summary_result=value)

    assert [s.unit_id for s in summary_subjects(given, CASE)] == [
        "headline",
        "abstract",
        "agenda-1",
    ]
    statements = summary_statements(given, CASE)
    assert [
        (source.source_id, [line.text for line in source.lines])
        for source in statements[0].sources
    ] == [
        ("headline", ["배포 일정"]),
        ("abstract", ["회의 정리입니다."]),
        ("section-1", ["안건 핵심입니다."]),
    ]
