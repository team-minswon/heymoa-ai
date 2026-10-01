"""할 일 담당·기한 초안의 선별과 발화 창입니다.

회의 fixture 의 할 일 표: T1(캐시 적용, 발화 2)·T2(회의실 예약, 발화 4)·T3(부하 테스트, 발화 2).
화자 표: 1 은 `speaker-a` 입니다. 참여자 표: 1 은 민수(USER), 2 는 영희(GUEST)입니다.
"""

from dataclasses import replace
from datetime import date

import pytest

from heymoa.application.dto.assignee import ParticipantAssignee, SpeakerAssignee
from heymoa.application.dto.meeting_analysis.assignment import (
    AssigneeDraft,
    Assignment,
    AssignmentDraft,
    AssignmentDrafts,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingParticipant,
    OriginalCitation,
    ParticipantKind,
    ProposalReference,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_assignments import (
    AssignmentScreening,
    resolve_assignee,
    screen_assignments,
    select_assignment_windows,
)
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus

T1, T2, T3 = (ProposalReference(Tsid(number), 1) for number in (3, 4, 7))
MINSU = ParticipantAssignee(ParticipantKind.USER, Tsid(900))


@pytest.fixture
def people(meeting: MeetingInput) -> MeetingInput:
    return replace(
        meeting,
        participants=(
            MeetingParticipant(ParticipantKind.USER, Tsid(900), "민수"),
            MeetingParticipant(ParticipantKind.GUEST, Tsid(901), "영희"),
        ),
    )


def _draft(
    action_item: int,
    *,
    assignee: AssigneeDraft | None = None,
    candidates: tuple[AssigneeDraft, ...] = (),
    due: str | None = None,
) -> AssignmentDraft:
    return AssignmentDraft(action_item, assignee, candidates, due, (), (2,))


def _screen(meeting: MeetingInput, *drafts: AssignmentDraft) -> AssignmentScreening:
    return screen_assignments(meeting, AssignmentDrafts(drafts))


def _undetermined(proposal: ProposalReference) -> Assignment:
    return Assignment(proposal, None, (), None, (), ())


def test_모델이_빠뜨린_할_일은_미정으로_채웁니다(meeting: MeetingInput) -> None:
    screening = _screen(meeting, _draft(2, assignee=AssigneeDraft(1, None)))
    assert screening.assignments == (
        _undetermined(T1),
        Assignment(T2, SpeakerAssignee("speaker-a"), (), None, (), (Tsid(102),)),
        _undetermined(T3),
    )


def test_표_밖_할_일_번호는_사유를_남기고_버립니다(meeting: MeetingInput) -> None:
    screening = _screen(meeting, _draft(9, due="2026-09-20"))
    assert [item.action_item for item in screening.dropped] == [9]


def test_철회한_할_일의_판정은_사유를_남기고_버립니다(meeting: MeetingInput) -> None:
    retracted = replace(
        meeting,
        proposals=tuple(
            replace(item, status=ProposalStatus.CLOSED, close_reason=CloseReason.RETRACTED)
            if item.reference == T1
            else item
            for item in meeting.proposals
        ),
    )
    screening = _screen(retracted, _draft(1, due="2026-09-20"))
    assert [item.action_item for item in screening.dropped] == [1]


def test_같은_할_일의_두_번째_판정은_버리고_첫_판정을_둡니다(meeting: MeetingInput) -> None:
    screening = _screen(meeting, _draft(1, due="2026-09-20"), _draft(1, due="2026-09-30"))
    assert screening.assignments[0].due == date(2026, 9, 20)


def test_확정_담당과_후보가_함께_오면_담당만_미정으로_두고_기한은_남깁니다(
    people: MeetingInput,
) -> None:
    draft = _draft(
        1,
        assignee=AssigneeDraft(1, None),
        candidates=(AssigneeDraft(None, 1),),
        due="2026-09-20",
    )
    assignment = _screen(people, draft).assignments[0]
    assert (assignment.assignee, assignment.assignee_candidates, assignment.due) == (
        None,
        (),
        date(2026, 9, 20),
    )


def test_날짜가_아닌_기한은_기한만_미정으로_두고_담당은_남깁니다(meeting: MeetingInput) -> None:
    assignment = _screen(
        meeting, _draft(1, assignee=AssigneeDraft(1, None), due="다음 주")
    ).assignments[0]
    assert (assignment.assignee, assignment.due) == (SpeakerAssignee("speaker-a"), None)


def test_요청_밖_참여자_번호는_담당만_미정으로_두고_기한은_남깁니다(people: MeetingInput) -> None:
    assignment = _screen(
        people, _draft(1, assignee=AssigneeDraft(None, 5), due="2026-09-20")
    ).assignments[0]
    assert (assignment.assignee, assignment.due) == (None, date(2026, 9, 20))


@pytest.fixture
def speakerless(people: MeetingInput) -> MeetingInput:
    """화자 분리 잡이 없거나 실패한 회의입니다. 서버는 화자 표와 발화의 화자를 비워 보냅니다."""
    return replace(
        people,
        utterances=tuple(replace(item, speaker_id=None) for item in people.utterances),
        speakers=(),
        read=replace(people.read, speakers_processed=False, speaker_source_segment_ids=None),
    )


def test_화자_정보가_없는_회의는_확정_담당을_후보로_내립니다(speakerless: MeetingInput) -> None:
    """발화의 주인을 모르므로 틀린 사람이 담당으로 박히지 않게 사람이 검토에서 고르게 둡니다."""
    assignment = _screen(speakerless, _draft(1, assignee=AssigneeDraft(None, 1))).assignments[0]
    assert (assignment.assignee, assignment.assignee_candidates) == (None, (MINSU,))


def test_빈_화자_표의_화자_번호는_담당만_미정으로_두고_기한은_남깁니다(
    speakerless: MeetingInput,
) -> None:
    """서버는 요청 밖 화자 참조 하나로 콜백 전체를 거절하므로, 표 밖 화자는 AI 밖으로 나가지 않아야 합니다."""
    assignment = _screen(
        speakerless, _draft(1, assignee=AssigneeDraft(1, None), due="2026-09-20")
    ).assignments[0]
    assert (assignment.assignee, assignment.assignee_candidates, assignment.due) == (
        None,
        (),
        date(2026, 9, 20),
    )


def test_같은_참여자를_가리키는_담당_후보는_하나로_합칩니다(people: MeetingInput) -> None:
    draft = _draft(1, candidates=(AssigneeDraft(None, 1), AssigneeDraft(None, 1)))
    assert _screen(people, draft).assignments[0].assignee_candidates == (MINSU,)


@pytest.mark.parametrize(("speaker", "participant"), [(1, 1), (None, None)])
def test_담당은_화자와_참여자_중_하나만_가리켜야_합니다(
    people: MeetingInput, speaker: int | None, participant: int | None
) -> None:
    with pytest.raises(ValueError, match="하나만"):
        resolve_assignee(people, AssigneeDraft(speaker, participant))


def test_같은_할_일의_두_번째_판정은_말없이_버리지_않고_사유를_남깁니다(
    meeting: MeetingInput,
) -> None:
    screening = _screen(meeting, _draft(1, due="2026-09-20"), _draft(1, due="2026-09-30"))
    assert [item.reason for item in screening.dropped] == [
        "같은 할 일의 담당·기한이 두 번 왔습니다"
    ]


def test_담당과_기한이_둘_다_어긋나면_담당_사유부터_차례로_남깁니다(people: MeetingInput) -> None:
    draft = _draft(
        1, assignee=AssigneeDraft(1, None), candidates=(AssigneeDraft(None, 1),), due="다음 주"
    )
    assert [item.reason for item in _screen(people, draft).dropped] == [
        "확정 담당과 담당 후보가 함께 왔습니다",
        "기한은 YYYY-MM-DD 날짜여야 합니다",
    ]


def test_발화_창이_0이면_인용_발화만_고릅니다(meeting: MeetingInput) -> None:
    windows = select_assignment_windows(meeting, 0).windows
    assert [window.utterances for window in windows] == [(Tsid(102),), (Tsid(104),), (Tsid(102),)]


def test_인용이_여럿이라_창이_겹치면_겹친_발화를_한_번만_순서대로_고릅니다(
    meeting: MeetingInput,
) -> None:
    """T1 이 발화 1·3 을 인용하면 창 1 은 발화 1~2 와 2~4 이고 발화 2 가 겹칩니다."""
    cited = tuple(OriginalCitation(Tsid(id_), CitationRole.SUPPORTS) for id_ in (101, 103))
    twice = replace(
        meeting,
        proposals=tuple(
            replace(item, citations=cited) if item.reference == T1 else item
            for item in meeting.proposals
        ),
    )
    assert select_assignment_windows(twice, 1).windows[0].utterances == (
        Tsid(101),
        Tsid(102),
        Tsid(103),
        Tsid(104),
    )


def test_발화_창은_인용_발화_앞뒤를_전사_양끝에서_자릅니다(meeting: MeetingInput) -> None:
    windows = select_assignment_windows(meeting, 2).windows
    assert [window.utterances for window in windows] == [
        (Tsid(101), Tsid(102), Tsid(103), Tsid(104)),
        (Tsid(102), Tsid(103), Tsid(104)),
        (Tsid(101), Tsid(102), Tsid(103), Tsid(104)),
    ]
