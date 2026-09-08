from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_analysis.comparison import (
    ApprovedUpdate,
    ContentChange,
    ReviewSupport,
    TextChange,
)
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
    ProjectSnapshot,
    TaskStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind


@pytest.fixture
def snapshot() -> ProjectSnapshot:
    evidence = ApprovedEvidence(Tsid(1), Tsid(2), Tsid(3), "원본 발화")
    decision = ApprovedItem(
        ApprovedReference(Tsid(4), 1),
        ProposalKind.DECISION,
        "기존 결정",
        True,
        None,
        None,
        None,
        (evidence.id,),
    )
    action = ApprovedItem(
        ApprovedReference(Tsid(5), 2),
        ProposalKind.ACTION_ITEM,
        "기존 작업",
        True,
        TaskStatus.OPEN,
        "담당 표현",
        "다음 주",
        (evidence.id,),
    )
    relation = ApprovedRelation(
        Tsid(6),
        decision.reference,
        action.reference,
        "FUTURE_KIND",
        "새 의미",
        2,
        "승인한 근거",
        (evidence.id,),
    )
    return ProjectSnapshot(
        Tsid(7), None, 0, 1, True, True, (decision, action), (relation,), (evidence,)
    )


def test_과거_항목과_연결은_보존하되_현재_비교에서_제외합니다(snapshot: ProjectSnapshot) -> None:
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    assert (changed.current_items, changed.current_relations, changed.relations) == (
        (snapshot.items[1],),
        (),
        snapshot.relations,
    )


@pytest.mark.parametrize("invalid", ["duplicate", "revision", "evidence"])
def test_승인본_참조가_어긋나면_정상_빈_집합으로_처리하지_않습니다(
    snapshot: ProjectSnapshot, invalid: str
) -> None:
    with pytest.raises(ValueError):
        if invalid == "duplicate":
            replace(snapshot, items=(*snapshot.items, snapshot.items[0]))
        elif invalid == "revision":
            replace(
                snapshot,
                relations=(replace(snapshot.relations[0], source=ApprovedReference(Tsid(4), 9)),),
            )
        else:
            replace(snapshot, evidence=())


@pytest.mark.parametrize(
    "kind,status", [(ProposalKind.DECISION, TaskStatus.COMPLETED), (ProposalKind.ACTION_ITEM, None)]
)
def test_업무_상태는_명제_원장_상태와_분리합니다(
    snapshot: ProjectSnapshot, kind: ProposalKind, status: TaskStatus | None
) -> None:
    with pytest.raises(ValueError, match="업무 상태"):
        replace(snapshot.items[0], kind=kind, task_status=status)


def test_미변경과_해제를_구별하고_상대_기한을_원문으로_보존합니다() -> None:
    support = ReviewSupport(ReviewReference(Tsid(10), 3), (Tsid(3),))
    unchanged = ApprovedUpdate(ApprovedReference(Tsid(5), 2), (support,))
    changed = replace(unchanged, assignee=TextChange(None), due=TextChange("다음 주"))
    assert (unchanged.evidence_only, changed.evidence_only, changed.assignee, changed.due) == (
        True,
        False,
        TextChange(None),
        TextChange("다음 주"),
    )


@pytest.mark.parametrize("content", ["", "   "])
def test_내용을_빈_값으로_지우지_않습니다(content: str) -> None:
    with pytest.raises(ValueError, match="해제"):
        ContentChange(content)


@pytest.mark.parametrize("citations", [(), (Tsid(3), Tsid(3))])
def test_효과의_근거는_누락이나_중복을_허용하지_않습니다(citations: tuple[Tsid, ...]) -> None:
    with pytest.raises(ValueError, match="근거"):
        ReviewSupport(ReviewReference(Tsid(10), 3), citations)
