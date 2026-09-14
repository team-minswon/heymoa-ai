from benchmarks.meeting.subjects import evaluation_subjects, relation_subjects, summary_subjects
from tests.unit.benchmarks.meeting.checks.rows import (
    ACTION,
    CASE,
    DECISION,
    RECEIPT,
    cluster,
    evaluation,
    failed,
    relation,
    row,
    summary,
)


def test_관계마다_판정_단위_하나를_낸다() -> None:
    given = row([relation(), relation(DECISION, RECEIPT)])
    assert [s.unit_id for s in relation_subjects(given, CASE)] == ["relation-1", "relation-2"]


def test_관계의_근거는_전사_줄_번호로_보인다() -> None:
    assert "근거 줄: [2]" in relation_subjects(row([relation()]), CASE)[0].output


def test_관계의_끝점은_맥락의_명제_번호로_보인다() -> None:
    assert "[P1] → [P2]" in relation_subjects(row([relation()]), CASE)[0].output


def test_맥락에_명제_목록과_전사가_실린다() -> None:
    context = relation_subjects(row([relation()]), CASE)[0].context
    assert "[P2] 할 일: 지원님은 금요일까지 스테이징 workflow를 만듭니다." in context


def test_실패한_영역은_판정_단위를_내지_않는다() -> None:
    assert evaluation_subjects(failed("EVALUATION"), CASE) == ()


def test_평가_관찰마다_판정_단위_하나를_낸다() -> None:
    given = row(evaluation_result=evaluation())
    assert [s.unit_id for s in evaluation_subjects(given, CASE)] == ["observation-1"]


def test_요약_단락_문장마다_판정_단위_하나를_낸다() -> None:
    given = row(summary_result=summary([cluster(1, DECISION, ACTION)], mentioned=(DECISION,)))
    assert [s.unit_id for s in summary_subjects(given, CASE)] == ["sentence-1-1"]
