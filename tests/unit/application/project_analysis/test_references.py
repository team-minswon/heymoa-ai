from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.review import (
    ReviewItem,
    ReviewReference,
    ReviewSnapshot,
)
from heymoa.application.dto.project_analysis.comparison import (
    ApprovedUpdate,
    NewApproval,
    ProjectComparison,
    ProjectRelation,
    ReviewSupport,
    TextChange,
    UnresolvedReview,
)
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot, TaskStatus
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.project_references import (
    resolve_review,
    validate_project_comparison,
    validate_project_summary,
)
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from tests.unit.application.meeting_analysis import conftest as meetings
from tests.unit.application.project_analysis import test_values as values

meeting = meetings.meeting
snapshot = values.snapshot


@pytest.fixture
def inputs(meeting: MeetingInput, snapshot: ProjectSnapshot) -> ProjectInput:
    review = ReviewSnapshot(
        Tsid(1000),
        1,
        tuple(
            ReviewItem(
                ReviewReference(Tsid(1001 + index), 1),
                kind,
                "새 검토 내용",
                True,
                meeting.proposals[0].citations,
                None,
            )
            for index, kind in enumerate((ProposalKind.DECISION, ProposalKind.ACTION_ITEM))
        ),
    )
    return ProjectInput(
        replace(snapshot, project_id=meeting.project_id), replace(meeting, review=review)
    )


def comparison(inputs: ProjectInput, kind: ProjectRelationKind) -> ProjectComparison:
    action = kind is not ProjectRelationKind.REPLACES
    source = resolve_review(inputs, 2 if kind is ProjectRelationKind.MENTIONS else 1, 1)
    target = inputs.project.items[int(action)].reference
    citations = (Tsid(101),)
    support = ReviewSupport(source, citations)
    update = ApprovedUpdate(target, (support,))
    additions: tuple[NewApproval, ...] = ()
    if kind is ProjectRelationKind.REPLACES:
        update = replace(update, current=False)
        additions = (NewApproval(support),)
    elif kind is ProjectRelationKind.COMPLETES:
        update = replace(update, task_status=TaskStatus.COMPLETED)
    relation = ProjectRelation(
        source, target, kind, RelationJudgment.PROPOSED, "관계 이유", None, citations, (Tsid(1),)
    )
    other = resolve_review(inputs, 1 if kind is ProjectRelationKind.MENTIONS else 2, 1)
    return ProjectComparison(
        (relation,), (update,), additions, unresolved=(UnresolvedReview(other, "추가 확인 필요"),)
    )


@pytest.mark.parametrize(
    "kind",
    [ProjectRelationKind.REPLACES, ProjectRelationKind.MENTIONS, ProjectRelationKind.COMPLETES],
)
def test_관계와_명시_효과를_서로_다른_값으로_검증합니다(
    inputs: ProjectInput, kind: ProjectRelationKind
) -> None:
    result = comparison(inputs, kind)
    assert validate_project_comparison(inputs, result) == result


@pytest.mark.parametrize("invalid", ["revision", "evidence", "effect", "source"])
def test_낡은_참조와_근거_효과_불일치를_거절합니다(inputs: ProjectInput, invalid: str) -> None:
    result = comparison(inputs, ProjectRelationKind.COMPLETES)
    relation = result.relations[0]
    if invalid == "revision":
        relation = replace(relation, target=replace(relation.target, revision=99))
    elif invalid == "evidence":
        relation = replace(relation, approved_evidence=(Tsid(999),))
    elif invalid == "source":
        relation = replace(relation, source=resolve_review(inputs, 2, 1))
    else:
        result = replace(result, updates=(replace(result.updates[0], task_status=TaskStatus.OPEN),))
    with pytest.raises(ValueError):
        validate_project_comparison(inputs, replace(result, relations=(relation,)))


@pytest.mark.parametrize(
    "field,change", [("assignee", TextChange("없는 담당자")), ("due", TextChange("2099-12-31"))]
)
def test_근거에_없는_담당과_정규화한_기한을_만들지_않습니다(
    inputs: ProjectInput, field: str, change: TextChange
) -> None:
    support = ReviewSupport(resolve_review(inputs, 2, 1), (Tsid(101),))
    update = ApprovedUpdate(
        inputs.project.items[1].reference,
        (support,),
        assignee=change if field == "assignee" else None,
        due=change if field == "due" else None,
    )
    with pytest.raises(ValueError, match="원문|표현"):
        validate_project_comparison(inputs, ProjectComparison((), (update,), ()))


def test_이력_항목을_현재_요약의_근거로_승격하지_않습니다(snapshot: ProjectSnapshot) -> None:
    source = ApprovedSource(snapshot.items[0].reference, (Tsid(1),))
    result = ProjectSummary(
        (SummaryStatement(SummarySection.DIRECTION, "방향", "이전 방향", (source,)),), "기준"
    )
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    with pytest.raises(ValueError, match="현재 입력"):
        validate_project_summary(changed, result)


def test_비교에서_항목이_누락되면_정상_관계_없음으로_처리하지_않습니다(
    inputs: ProjectInput,
) -> None:
    with pytest.raises(ValueError, match="빠진 검토 항목"):
        validate_project_comparison(inputs, ProjectComparison((), (), ()))


@pytest.mark.parametrize(
    "texts,cited,accepted",
    [
        (("다음 주", "금요일까지 확인합니다"), (0, 1), False),
        (("다음 주 금요일까지 확인합니다", "추가 보고"), (0,), True),
        (("추가 보고", "다음 주 금요일까지 확인합니다"), (0,), False),
    ],
)
def test_기한은_선택한_근거의_개별_발화에서_확인합니다(
    inputs: ProjectInput, texts: tuple[str, str], cited: tuple[int, ...], accepted: bool
) -> None:
    assert inputs.meeting is not None
    utterances = tuple(
        replace(item, text=texts[index]) if index < len(texts) else item
        for index, item in enumerate(inputs.meeting.utterances)
    )
    inputs = replace(inputs, meeting=replace(inputs.meeting, utterances=utterances))
    result = comparison(inputs, ProjectRelationKind.MENTIONS)
    support = ReviewSupport(
        result.updates[0].support[0].item, tuple(utterances[i].id for i in cited)
    )
    update = replace(result.updates[0], support=(support,), due=TextChange("다음 주 금요일"))
    result = replace(result, relations=(), updates=(update,))
    if accepted:
        assert validate_project_comparison(inputs, result) == result
    else:
        with pytest.raises(ValueError, match="기한 표현"):
            validate_project_comparison(inputs, result)
