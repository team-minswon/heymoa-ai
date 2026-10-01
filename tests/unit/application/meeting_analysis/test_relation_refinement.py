"""회의 뒤 관계 다듬기의 코드 몫(이어받기·덩어리·되돌리기·모으기)을 봅니다.

fixture 의 라벨: I1 이슈, D1 결정, T1·T2·T3 할 일, D2 철회된 결정, Q1 해결된 질문.
"""

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.refinement import (
    InheritedRelations,
    LinkDraft,
    LinkDrafts,
    LinkInput,
    LinkOutcome,
    LinkPurpose,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.application.interfaces.proposal_index import IndexedProposal
from heymoa.application.services.meeting_references import resolve_label
from heymoa.application.services.meeting_relation_assembly import (
    assemble_relations,
    to_relations,
)
from heymoa.application.services.meeting_relation_refinement import (
    build_relation,
    inherit_relations,
    plan_clusters,
    rank_representatives,
    related_probes,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdge,
    RelationState,
    RelationStatus,
)
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().relations


def ref(meeting: MeetingInput, label: str) -> ProposalReference:
    return resolve_label(meeting, label)


def draft(
    meeting: MeetingInput, source: str, target: str, kind: MeetingRelationKind
) -> MeetingRelation:
    return build_relation(
        POLICY,
        ref(meeting, source),
        ref(meeting, target),
        kind,
        RelationJudgment.UNCERTAIN,
        "초안입니다.",
        (),
    )


def link(child: int, parent: int | None, kind: str | None = "IMPLEMENTS") -> LinkDraft:
    return LinkDraft(child, parent, kind, RelationJudgment.PROPOSED, "근거입니다.", (1,))


def refine_call(meeting: MeetingInput, *drafts: MeetingRelation) -> LinkInput:
    """D1·T1·T2 덩어리입니다. 번호는 P1=D1, P2=T1, P3=T2 입니다."""
    labels = ("D1", "T1", "T2")
    proposals = tuple(
        p for label in labels for p in meeting.proposals if p.reference == ref(meeting, label)
    )
    refs = tuple(p.reference for p in proposals)
    return LinkInput(meeting, LinkPurpose.REFINE, proposals, refs, refs, drafts)


def state(
    edge: RelationEdge, *, human: bool = False, status: RelationStatus = RelationStatus.PROPOSED
) -> RelationState:
    return RelationState(edge, status, False, human, 1, 1)


def edge(meeting: MeetingInput, source: str, target: str, kind: str) -> RelationEdge:
    return RelationEdge(str(ref(meeting, source).id), str(ref(meeting, target).id), kind)


def test_할_일에서_결정으로_가는_실행만_받습니다(meeting: MeetingInput) -> None:
    call = refine_call(meeting)
    kept, dropped = to_relations(call, LinkDrafts((link(2, 1), link(1, 2)), ()), POLICY)
    assert ([(r.source, r.target) for r in kept], dropped) == (
        [(ref(meeting, "T1"), ref(meeting, "D1"))],
        1,
    )


def test_반박은_부모_칸에_올_수_없습니다(meeting: MeetingInput) -> None:
    call = refine_call(meeting)
    kept, dropped = to_relations(call, LinkDrafts((link(2, 1, "CHALLENGES"),), ()), POLICY)
    assert (kept, dropped) == ((), 1)


def test_부모_없음은_관계도_버림도_아닙니다(meeting: MeetingInput) -> None:
    call = refine_call(meeting)
    assert to_relations(call, LinkDrafts((link(2, None, None),), ()), POLICY) == ((), 0)


def test_관계는_정책의_이름과_버전을_싣습니다(meeting: MeetingInput) -> None:
    (relation,), _ = to_relations(refine_call(meeting), LinkDrafts((link(2, 1),), ()), POLICY)
    rule = POLICY.rule("IMPLEMENTS")
    assert (relation.label, relation.definition_version) == (rule.label, rule.version)


def test_부모_관계만으로_덩어리를_묶고_혼자인_결정은_한_명짜리_덩어리입니다(
    meeting: MeetingInput,
) -> None:
    drafts = (
        draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS),
        draft(meeting, "T2", "T3", MeetingRelationKind.CHALLENGES),
    )
    clusters, alone = plan_clusters(meeting, drafts)
    assert (
        sorted(len(c.members) for c in clusters),
        {ref(meeting, label) for label in ("T2", "T3")} <= set(alone),
    ) == ([1, 1, 2], True)


def test_덩어리_대표는_결정입니다(meeting: MeetingInput) -> None:
    clusters, _ = plan_clusters(
        meeting, (draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS),)
    )
    (pair,) = [c for c in clusters if len(c.members) == 2]
    assert pair.representative == ref(meeting, "D1")


def test_명제마다_부모는_하나이고_먼저_온_것이_남습니다(meeting: MeetingInput) -> None:
    call = refine_call(meeting)
    outcome = LinkOutcome(LinkDrafts((link(2, 1), link(2, 3, "DETAILS")), ()), None)
    refined = assemble_relations(InheritedRelations(()), (), (call,), (outcome,), POLICY)
    assert [r.kind for r in refined.relations] == [MeetingRelationKind.IMPLEMENTS]


def test_같은_쌍에는_관계가_하나입니다(meeting: MeetingInput) -> None:
    call = refine_call(meeting)
    challenge = LinkDrafts(
        (link(2, 1),),
        (),
    )
    reverse = draft(meeting, "D1", "T1", MeetingRelationKind.CHALLENGES)
    refined = assemble_relations(
        InheritedRelations((), (reverse,)),
        (),
        (call,),
        (LinkOutcome(challenge, None),),
        POLICY,
    )
    assert len(refined.relations) == 1


def test_다듬기가_실패한_덩어리는_초안을_그대로_내고_실패를_남깁니다(meeting: MeetingInput) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS)
    call = refine_call(meeting, initial)
    refined = assemble_relations(
        InheritedRelations((initial,)),
        (),
        (call,),
        (LinkOutcome(None, UnitFailure.TIMEOUT),),
        POLICY,
    )
    assert (refined.relations, refined.report.failures, refined.report.inherited) == (
        (initial,),
        (UnitFailure.TIMEOUT,),
        1,
    )


def test_다듬기가_종류를_바꾸면_바꾼_수로_셉니다(meeting: MeetingInput) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.ADDRESSES)
    call = refine_call(meeting, initial)
    outcome = LinkOutcome(LinkDrafts((link(2, 1),), ()), None)
    refined = assemble_relations(InheritedRelations((initial,)), (), (call,), (outcome,), POLICY)
    assert (refined.report.changed, refined.report.cut) == (1, 0)


def test_다듬기가_부모를_비우면_끊은_수로_셉니다(meeting: MeetingInput) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS)
    call = refine_call(meeting, initial)
    outcome = LinkOutcome(LinkDrafts((link(2, None, None),), ()), None)
    refined = assemble_relations(InheritedRelations((initial,)), (), (call,), (outcome,), POLICY)
    assert (refined.relations, refined.report.cut) == ((), 1)


def test_원장_초안은_판을_이번_명제의_현재_판으로_붙입니다(meeting: MeetingInput) -> None:
    inherited = inherit_relations(
        {edge(meeting, "T1", "D1", "IMPLEMENTS"): state(edge(meeting, "T1", "D1", "IMPLEMENTS"))},
        meeting,
        POLICY,
    )
    assert [(r.source, r.target) for r in inherited.drafts] == [
        (ref(meeting, "T1"), ref(meeting, "D1"))
    ]


def test_사람이_기각한_쌍은_다시_만들지_않습니다(meeting: MeetingInput) -> None:
    rejected = edge(meeting, "T1", "D1", "IMPLEMENTS")
    inherited = inherit_relations(
        {rejected: state(rejected, human=True, status=RelationStatus.REJECTED)}, meeting, POLICY
    )
    call = refine_call(meeting)
    outcome = LinkOutcome(LinkDrafts((link(2, 1),), ()), None)
    refined = assemble_relations(inherited, (), (call,), (outcome,), POLICY)
    assert refined.relations == ()


def test_사람이_승인한_관계는_다듬기가_덮지_않습니다(meeting: MeetingInput) -> None:
    approved = edge(meeting, "T1", "D1", "IMPLEMENTS")
    inherited = inherit_relations(
        {approved: state(approved, human=True, status=RelationStatus.APPROVED)}, meeting, POLICY
    )
    call = refine_call(meeting)
    outcome = LinkOutcome(LinkDrafts((link(2, 3, "DETAILS"),), ()), None)
    refined = assemble_relations(inherited, (), (call,), (outcome,), POLICY)
    assert [(r.kind, r.judgment) for r in refined.relations] == [
        (MeetingRelationKind.IMPLEMENTS, RelationJudgment.PROPOSED)
    ]


def test_정의에_맞지_않는_원장_관계는_이어받지_않습니다(meeting: MeetingInput) -> None:
    wrong = edge(meeting, "D1", "T1", "IMPLEMENTS")
    inherited = inherit_relations({wrong: state(wrong)}, meeting, POLICY)
    assert inherited.drafts == ()


def test_판단_보류한_부모는_부모_없음입니다(meeting: MeetingInput) -> None:
    """부모가 확실하지 않은 명제는 접지 않고 최상위 바로 아래에 둡니다."""
    uncertain = LinkDraft(2, 1, "IMPLEMENTS", RelationJudgment.UNCERTAIN, "약합니다.", ())
    assert to_relations(refine_call(meeting), LinkDrafts((uncertain,), ()), POLICY) == ((), 0)


def test_혼자인_명제마다_대표를_색인_순위로_세웁니다(meeting: MeetingInput) -> None:
    clusters, alone = plan_clusters(meeting, ())
    issue = ref(meeting, "I1")
    measured = [(IndexedProposal(issue.id, 0.9, None),) for _ in alone]
    ranked = rank_representatives(
        meeting, alone, clusters, measured, load_policies().live.retrieval
    )
    assert all(order[0] == issue for order in ranked.values())


def test_색인_질의는_명제_본문과_근거_발화입니다(meeting: MeetingInput) -> None:
    (probe,) = related_probes(meeting, (ref(meeting, "T1"),))
    item = next(p for p in meeting.proposals if p.reference == ref(meeting, "T1"))
    assert probe.text.startswith(item.content)
