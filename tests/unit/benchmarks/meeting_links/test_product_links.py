"""연속 회의 묶음을 제품 입력으로 옮기고, 제품 연결을 판정 행으로 되돌리는가. 모델은 부르지 않습니다."""

from benchmarks.meeting_links.data import Meeting
from benchmarks.meeting_links.inputs import MeetingInputs, Proposal, Utterance
from benchmarks.meeting_links.product import _input, _note_id, _rows
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import MeetingLinkDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.relations.meeting_link import LinkFate

PAST = Meeting(
    MeetingInputs(
        "m1",
        (Utterance(1, "A", "숫자 버튼을 넣습니다."),),
        (Proposal("1WCCS2EQ055GP", "DECISION", "숫자 버튼을 넣는다.", "OPEN", (1,), None),),
        (),
    ),
    "2026-01-01",
    "첫 회의",
)
NOW = Meeting(
    MeetingInputs(
        "m2",
        (Utterance(1, "A", "숫자 버튼 대신 스크롤 휠로 갑니다."),),
        (Proposal("2JNWYQ9HH2V2Q", "DECISION", "스크롤 휠로 바꾼다.", "OPEN", (1,), None),),
        (),
    ),
    "2026-01-08",
    "둘째 회의",
)


def _link(target_note: str) -> MeetingLinkDto:
    return MeetingLinkDto(
        source=ProposalReferenceDto(parse_tsid("2JNWYQ9HH2V2Q"), 1),
        target_note_id=_note_id(target_note),
        target=ProposalReferenceDto(parse_tsid("1WCCS2EQ055GP"), 1),
        fate=LinkFate.SUPERSEDES,
        evidence_sequences=(1,),
        reason="바꿨습니다",
    )


def test_앞선_회의가_제품의_앞선_노트로_실린다() -> None:
    inputs = _input(NOW, [PAST])
    assert [p.content for p in inputs.prior_notes[0].proposals] == ["숫자 버튼을 넣는다."]


def test_앞선_회의로_가는_연결은_실험_어휘의_행이_된다() -> None:
    [row] = _rows(NOW, [PAST], (_link("m1"),))
    assert (row["fate"], row["past_meeting"], row["past"]) == ("대체", "m1", "1WCCS2EQ055GP")


def test_앞선_회의가_아닌_연결은_판정하지_않는다() -> None:
    assert _rows(NOW, [PAST], (_link("m2"),)) == []
