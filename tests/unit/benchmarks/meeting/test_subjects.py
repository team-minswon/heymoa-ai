from dataclasses import replace
from typing import Any

from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.claims import summary_statements
from benchmarks.meeting.subjects import summary_subjects
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalStatus
from tests.unit.benchmarks.meeting.checks.rows import (
    ACTION,
    CASE,
    DECISION,
    OUTSIDE,
    failed,
    row,
    section,
    summary,
)

_KO = load_judge_text(Language.KO).meeting_subject


def test_실패한_영역은_판정_단위를_내지_않는다() -> None:
    assert summary_subjects(failed("SUMMARY"), CASE, text=_KO) == ()


def test_요약_안건_문장마다_판정_단위_하나를_낸다() -> None:
    given = row(summary_result=summary([section(1, DECISION, ACTION)], mentioned=(DECISION,)))
    assert [s.unit_id for s in summary_subjects(given, CASE, text=_KO)] == ["sentence-1-1"]


def test_새_정리와_안건_핵심도_판정에서_빠지지_않습니다() -> None:
    section_value = section(1, DECISION, ACTION) | {"summary": "안건 핵심입니다."}
    value = summary([section_value], headline="배포 일정") | {"abstract": "회의 정리입니다."}
    given = row(summary_result=value)

    assert [s.unit_id for s in summary_subjects(given, CASE, text=_KO)] == [
        "headline",
        "abstract",
        "agenda-1",
    ]
    statements = summary_statements(given, CASE)
    assert [
        (source.source_id, [line.text for line in source.lines]) for source in statements[0].sources
    ] == [
        ("headline", ["배포 일정"]),
        ("abstract", ["회의 정리입니다."]),
        ("section-1", ["안건 핵심입니다."]),
    ]


def _closed_unnamed_case() -> MeetingCase:
    """첫 명제를 철회로 닫고 첫 발화의 화자를 지운 케이스입니다."""
    inputs = CASE.inputs
    first = replace(
        inputs.proposals[0], status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED
    )
    unnamed = replace(inputs.utterances[0], speaker_id=None)
    return replace(
        CASE,
        inputs=replace(
            inputs,
            proposals=(first, *inputs.proposals[1:]),
            utterances=(unnamed, *inputs.utterances[1:]),
        ),
    )


def _full_row() -> dict[str, Any]:
    outside = {"text": "결론", "proposals": [{"id": OUTSIDE, "revision": 1}]}
    value = section(1, DECISION, ACTION) | {"summary": "안건 핵심입니다.", "conclusions": [outside]}
    decision = {"text": "결정 문장", "proposals": [{"id": DECISION, "revision": 1}]}
    return row(
        summary_result=summary([value], mentioned=(DECISION,), headline="배포 일정")
        | {"abstract": "회의 정리입니다.", "decisions": [decision]}
    )


def test_한국어_판정_단위는_언어_묶음을_거쳐도_글자가_같다() -> None:
    subjects = summary_subjects(
        _full_row(), _closed_unnamed_case(), text=load_judge_text(Language.KO).meeting_subject
    )

    assert [(s.unit_id, s.output) for s in subjects] + [("context", subjects[0].context)] == [
        ("headline", "배포 일정"),
        ("abstract", "회의 정리입니다."),
        ("agenda-1", "[안건 1 · 안건 1] 안건 핵심입니다."),
        ("decision-1", "[회의 결정] 결정 문장\n참조 명제: [P1]"),
        ("sentence-1-1", "[안건 1 · 안건 1] 문장\n참조 명제: [P1]"),
        ("sentence-1-2", f"[안건 1 · 안건 1] 결론\n참조 명제: [입력에 없는 명제 {OUTSIDE}]"),
        (
            "context",
            "## 명제\n"
            "[P1] 결정: GitHub Actions를 스테이징에만 도입합니다. (닫힘: RETRACTED)\n"
            "[P2] 할 일: 지원님은 금요일까지 스테이징 workflow를 만듭니다.\n"
            "[P3] 할 일: 지원님은 오늘 법인 카드 영수증을 제출합니다.\n\n"
            "## 전사\n"
            "[1] 화자 미상: GitHub Actions는 스테이징에만 도입합니다. 운영은 이번 범위가 아니에요.\n"
            "[2] 지원: 그 결정대로 제가 금요일까지 스테이징 workflow를 만들겠습니다.\n"
            "[3] 지원: 별도로 법인 카드 영수증은 제가 오늘 제출하겠습니다.\n"
            "[4] 민형: 영수증은 배포 작업과는 무관합니다.\n"
            "[5] 지원: 운영 배포 자동화는 아직 약속한 게 아닙니다.\n\n"
            "## 안건\n"
            "[안건 1 · 안건 1] [P1], [P2]",
        ),
    ]


def test_영어_판정_단위는_머리와_명제_종류를_영어로_싣는다() -> None:
    subjects = summary_subjects(
        _full_row(), _closed_unnamed_case(), text=load_judge_text(Language.EN).meeting_subject
    )

    assert [s.output for s in subjects[2:4]] + subjects[0].context.splitlines()[:2] == [
        "[Agenda 1 · 안건 1] 안건 핵심입니다.",
        "[Meeting decision] 결정 문장\nReferenced proposals: [P1]",
        "## Proposals",
        "[P1] Decision: GitHub Actions를 스테이징에만 도입합니다. (closed: RETRACTED)",
    ]


def test_영어_판정_단위는_입력_밖_명제와_화자_미상을_영어로_적는다() -> None:
    subjects = summary_subjects(
        _full_row(), _closed_unnamed_case(), text=load_judge_text(Language.EN).meeting_subject
    )

    assert (subjects[-1].output.splitlines()[-1], subjects[0].context.splitlines()[6]) == (
        f"Referenced proposals: [proposal not in the input: {OUTSIDE}]",
        "[1] unknown speaker: GitHub Actions는 스테이징에만 도입합니다. 운영은 이번 범위가 아니에요.",
    )


def test_주장_판정_근거의_화자_미상은_고른_언어로_적는다() -> None:
    statements = summary_statements(
        _full_row(), _closed_unnamed_case(), unknown_speaker="unknown speaker"
    )

    assert statements[0].evidence[0].text.startswith("unknown speaker: ")


def test_주장_판정_근거의_화자_미상은_기본이_한국어다() -> None:
    statements = summary_statements(_full_row(), _closed_unnamed_case())

    assert statements[0].evidence[0].text.startswith("화자 미상: ")
