"""프로젝트 대비 초안의 선별입니다.

회의 fixture 의 라벨: I1(이슈)·D1(결정)·D2(철회한 결정)·T1·T2·T3(할 일)·Q1(질문), 발화 1~4.
도착 항목 표: 1 은 이전 결정, 2 는 열린 할 일입니다.
"""

from dataclasses import replace
from datetime import date

from heymoa.application.dto.meeting_analysis.assignment import AssigneeDraftDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    FieldChangeDto,
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
    TaskChangeDraftDto,
    TaskChangeDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relations.project_relations import (
    ProjectRelationScreening,
    screen_project_relations,
)
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

DECISION = ApprovedItemDto(
    ApprovedReferenceDto(Tsid(50), 1),
    ProposalKind.DECISION,
    "이전 결정",
    True,
    None,
    None,
    None,
    (),
)
TASK = ApprovedItemDto(
    ApprovedReferenceDto(Tsid(60), 2),
    ProposalKind.ACTION_ITEM,
    "캐시 설정 문서화",
    True,
    TaskStatus.OPEN,
    None,
    None,
    (Tsid(70),),
)
T1 = ProposalReferenceDto(Tsid(3), 1)


def _relation(kind: ProjectRelationKind, source: str, target: int) -> ProjectRelationDraftDto:
    return ProjectRelationDraftDto(
        kind, source, target, RelationJudgment.PROPOSED, "이유", None, (1,)
    )


def _change(
    source: str,
    target: int,
    *,
    assignee: FieldChangeDto[AssigneeDraftDto | None] | None = None,
    due: FieldChangeDto[str | None] | None = None,
) -> TaskChangeDraftDto:
    return TaskChangeDraftDto(source, target, assignee, due, "변경", (2,))


def _screen(
    meeting: MeetingInputDto,
    relations: tuple[ProjectRelationDraftDto, ...] = (),
    changes: tuple[TaskChangeDraftDto, ...] = (),
    sources: tuple[ProposalReferenceDto, ...] | None = None,
) -> ProjectRelationScreening:
    """`sources` 를 안 주면 현재 명제 전부를 출발로 견준 입력입니다."""
    offered = (
        tuple(item.reference for item in meeting.current_items) if sources is None else sources
    )
    return screen_project_relations(
        ProjectRelationInputDto(
            meeting,
            tuple(ProjectRelationSourceDto(reference, ()) for reference in offered),
            (DECISION, TASK),
            (),
        ),
        ProjectRelationDraftsDto(relations, changes),
    )


def test_대체_관계에는_끝낼_표시를_붙입니다(meeting: MeetingInputDto) -> None:
    screening = _screen(meeting, (_relation(ProjectRelationKind.REPLACES, "D1", 1),))
    assert [(item.label, item.ends_target) for item in screening.relations] == [("대체", True)]


def test_완료_관계는_도착_할_일의_상태_변경_제안을_만듭니다(meeting: MeetingInputDto) -> None:
    screening = _screen(meeting, (_relation(ProjectRelationKind.COMPLETES, "T1", 2),))
    assert screening.task_changes == (
        TaskChangeDto(T1, TASK.reference, TaskStatus.COMPLETED, None, None, "이유", (Tsid(101),)),
    )


def test_모델이_낸_같은_할_일_변경에_완료_상태를_싣습니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        (_relation(ProjectRelationKind.COMPLETES, "T1", 2),),
        (_change("T1", 2, due=FieldChangeDto("2026-09-20")),),
    )
    assert screening.task_changes == (
        TaskChangeDto(
            T1,
            TASK.reference,
            TaskStatus.COMPLETED,
            None,
            FieldChangeDto(date(2026, 9, 20)),
            "변경",
            (Tsid(102),),
        ),
    )


def test_허용하지_않는_방향과_철회한_출발은_그_관계만_버립니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        (
            _relation(ProjectRelationKind.REPLACES, "I1", 1),
            _relation(ProjectRelationKind.REPLACES, "D2", 1),
            _relation(ProjectRelationKind.REPLACES, "D1", 1),
        ),
    )
    assert (len(screening.relations), len(screening.dropped)) == (1, 2)


def test_현황_보고로_할_일을_끝내는_관계를_받습니다(meeting: MeetingInputDto) -> None:
    """할 일 「회의실을 예약합니다.」를 현황 보고 S1 로 바꿉니다. 「배포 끝났습니다」가 할 일을 닫는 길입니다."""
    proposals = tuple(
        replace(proposal, kind=ProposalKind.STATUS_REPORT)
        if proposal.content == "회의실을 예약합니다."
        else proposal
        for proposal in meeting.proposals
    )
    screening = _screen(
        replace(meeting, proposals=proposals),
        (_relation(ProjectRelationKind.COMPLETES, "S1", 2),),
    )
    assert [item.kind for item in screening.relations] == [ProjectRelationKind.COMPLETES]


def test_버린_판정을_사유별로_셉니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        (
            _relation(ProjectRelationKind.REPLACES, "D2", 1),
            _relation(ProjectRelationKind.MENTIONS, "D2", 1),
            _relation(ProjectRelationKind.REPLACES, "D1", 1),
            _relation(ProjectRelationKind.REPLACES, "D1", 1),
        ),
    )
    assert screening.count_drops() == {
        "프로젝트와 견준 출발 명제가 아닙니다": 2,
        "같은 관계가 두 번 왔습니다": 1,
    }


def test_할_일이_아닌_도착의_변경과_표_밖_도착은_버립니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        (_relation(ProjectRelationKind.MENTIONS, "D1", 9),),
        (_change("D1", 1, due=FieldChangeDto("2026-09-20")),),
    )
    assert (screening.relations, screening.task_changes, len(screening.dropped)) == ((), (), 2)


def test_빈_조건은_없음으로_둡니다(meeting: MeetingInputDto) -> None:
    draft = replace(_relation(ProjectRelationKind.COEXISTS, "D1", 1), conditions="  ")
    assert [item.conditions for item in _screen(meeting, (draft,)).relations] == [None]


def test_같은_할_일에_완료와_취소가_함께_오면_뒤의_것을_버립니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        (
            _relation(ProjectRelationKind.COMPLETES, "T1", 2),
            _relation(ProjectRelationKind.CANCELS, "T1", 2),
        ),
    )
    assert (
        [item.kind for item in screening.relations],
        [item.status for item in screening.task_changes],
    ) == ([ProjectRelationKind.COMPLETES], [TaskStatus.COMPLETED])


def test_같은_관계가_두_번_오면_첫_관계만_둡니다(meeting: MeetingInputDto) -> None:
    first = replace(_relation(ProjectRelationKind.REPLACES, "D1", 1), reason="첫 이유")
    second = replace(first, reason="둘째 이유")
    assert [item.reason for item in _screen(meeting, (first, second)).relations] == ["첫 이유"]


def test_같은_할_일_변경이_두_번_오면_첫_변경만_둡니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        changes=(
            _change("T1", 2, due=FieldChangeDto("2026-09-20")),
            _change("T1", 2, due=FieldChangeDto("2026-09-30")),
        ),
    )
    assert [item.due for item in screening.task_changes] == [FieldChangeDto(date(2026, 9, 20))]


def test_완료_관계_없이_바꿀_것이_없는_할_일_변경은_버립니다(meeting: MeetingInputDto) -> None:
    assert _screen(meeting, changes=(_change("T1", 2),)).task_changes == ()


def test_날짜가_아닌_기한_변경은_그_필드만_미변경으로_둡니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        changes=(_change("T1", 2, assignee=FieldChangeDto(None), due=FieldChangeDto("다음 주")),),
    )
    assert screening.task_changes == (
        TaskChangeDto(T1, TASK.reference, None, FieldChangeDto(None), None, "변경", (Tsid(102),)),
    )


def test_요청_밖_담당은_그_필드만_미변경으로_둡니다(meeting: MeetingInputDto) -> None:
    screening = _screen(
        meeting,
        changes=(
            _change(
                "T1",
                2,
                assignee=FieldChangeDto(AssigneeDraftDto(9, None)),
                due=FieldChangeDto(None),
            ),
        ),
    )
    assert screening.task_changes == (
        TaskChangeDto(T1, TASK.reference, None, None, FieldChangeDto(None), "변경", (Tsid(102),)),
    )


def test_화자_정보가_없는_회의는_담당_지정_변경만_미변경으로_둡니다(
    meeting: MeetingInputDto,
) -> None:
    """할 일 변경에는 후보 칸이 없어, 발화의 주인을 모르는 회의에서는 새 담당을 박지 않습니다."""
    speakerless = replace(meeting, read=replace(meeting.read, speakers_processed=False))
    screening = _screen(
        speakerless,
        changes=(
            _change(
                "T1",
                2,
                assignee=FieldChangeDto(AssigneeDraftDto(1, None)),
                due=FieldChangeDto(None),
            ),
        ),
    )
    assert screening.task_changes == (
        TaskChangeDto(T1, TASK.reference, None, None, FieldChangeDto(None), "변경", (Tsid(102),)),
    )


def test_프로젝트_관계는_판단만_바꿔_다시_만들어도_끝낼_표시를_유지합니다(
    meeting: MeetingInputDto,
) -> None:
    (relation,) = _screen(meeting, (_relation(ProjectRelationKind.REPLACES, "D1", 1),)).relations
    assert replace(relation, judgment=RelationJudgment.UNCERTAIN).ends_target is True


def test_좁힌_출발에_없는_명제는_출발로_받지_않습니다(meeting: MeetingInputDto) -> None:
    """D1(id 2)은 열린 결정이지만 이번 입력의 출발로 고르지 않았습니다."""
    screening = _screen(meeting, (_relation(ProjectRelationKind.REPLACES, "D1", 1),), sources=(T1,))
    assert list(screening.dropped) == ["프로젝트와 견준 출발 명제가 아닙니다"]
