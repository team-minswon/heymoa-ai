"""회의 뒤 관계 다듬기의 코드 몫(이어받기·덩어리·되돌리기·모으기)을 봅니다.

fixture 의 라벨: I1 이슈, D1 결정, T1·T2·T3 할 일, D2 철회된 결정, Q1 해결된 질문.
"""

from collections.abc import Sequence
from dataclasses import replace

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.refinement import (
    InheritedRelationsDto,
    LinkDraftDto,
    LinkDraftsDto,
    LinkInputDto,
    LinkOutcomeDto,
    LinkPurpose,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelationDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.proposal_index import ProposalScoreDto
from heymoa.application.services.meeting_analysis.references import resolve_label
from heymoa.application.services.meeting_analysis.relations.assembly import (
    assemble_relations,
    to_relations,
)
from heymoa.application.services.meeting_analysis.relations.ranking import (
    rank_representatives,
    related_probes,
)
from heymoa.application.services.meeting_analysis.relations.refinement import (
    build_link_inputs,
    build_relation,
    inherit_relations,
    plan_clusters,
)
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdgeVo,
    RelationStateVo,
    RelationStatus,
)
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().relations


def ref(meeting: MeetingInputDto, label: str) -> ProposalReferenceDto:
    return resolve_label(meeting, label)


def draft(
    meeting: MeetingInputDto, source: str, target: str, kind: MeetingRelationKind
) -> MeetingRelationDto:
    return build_relation(
        POLICY,
        ref(meeting, source),
        ref(meeting, target),
        kind,
        RelationJudgment.UNCERTAIN,
        "초안입니다.",
        (),
    )


def link(child: int, parent: int | None, kind: str | None = "IMPLEMENTS") -> LinkDraftDto:
    return LinkDraftDto(child, parent, kind, RelationJudgment.PROPOSED, "근거입니다.", (1,))


def refine_call(meeting: MeetingInputDto, *drafts: MeetingRelationDto) -> LinkInputDto:
    """D1·T1·T2 덩어리입니다. 번호는 P1=D1, P2=T1, P3=T2 입니다."""
    labels = ("D1", "T1", "T2")
    proposals = tuple(
        p for label in labels for p in meeting.proposals if p.reference == ref(meeting, label)
    )
    refs = tuple(p.reference for p in proposals)
    return LinkInputDto(meeting, LinkPurpose.REFINE, proposals, refs, refs, drafts)


def state(
    edge: RelationEdgeVo, *, human: bool = False, status: RelationStatus = RelationStatus.PROPOSED
) -> RelationStateVo:
    return RelationStateVo(edge, status, False, human, 1, 1)


def edge(meeting: MeetingInputDto, source: str, target: str, kind: str) -> RelationEdgeVo:
    return RelationEdgeVo(str(ref(meeting, source).id), str(ref(meeting, target).id), kind)


def test_할_일에서_결정으로_가는_실행만_받습니다(meeting: MeetingInputDto) -> None:
    call = refine_call(meeting)
    kept, dropped = to_relations(call, LinkDraftsDto((link(2, 1), link(1, 2)), ()), POLICY)
    assert ([(r.source, r.target) for r in kept], dropped) == (
        [(ref(meeting, "T1"), ref(meeting, "D1"))],
        1,
    )


def test_반박은_부모_칸에_올_수_없습니다(meeting: MeetingInputDto) -> None:
    call = refine_call(meeting)
    kept, dropped = to_relations(call, LinkDraftsDto((link(2, 1, "CHALLENGES"),), ()), POLICY)
    assert (kept, dropped) == ((), 1)


def test_부모_없음은_관계도_버림도_아닙니다(meeting: MeetingInputDto) -> None:
    call = refine_call(meeting)
    assert to_relations(call, LinkDraftsDto((link(2, None, None),), ()), POLICY) == ((), 0)


def test_관계는_정책의_이름과_버전을_싣습니다(meeting: MeetingInputDto) -> None:
    (relation,), _ = to_relations(refine_call(meeting), LinkDraftsDto((link(2, 1),), ()), POLICY)
    rule = POLICY.rule("IMPLEMENTS")
    assert (relation.label, relation.definition_version) == (rule.label, rule.version)


def test_부모_관계만으로_덩어리를_묶고_혼자인_결정은_한_명짜리_덩어리입니다(
    meeting: MeetingInputDto,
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


def test_덩어리_대표는_결정입니다(meeting: MeetingInputDto) -> None:
    clusters, _ = plan_clusters(
        meeting, (draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS),)
    )
    (pair,) = [c for c in clusters if len(c.members) == 2]
    assert pair.representative == ref(meeting, "D1")


def test_명제마다_부모는_하나이고_먼저_온_것이_남습니다(meeting: MeetingInputDto) -> None:
    call = refine_call(meeting)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, 1), link(2, 3, "DETAILS")), ()), None)
    refined = assemble_relations(InheritedRelationsDto(()), (), (call,), (outcome,), POLICY)
    assert [r.kind for r in refined.relations] == [MeetingRelationKind.IMPLEMENTS]


def test_같은_쌍에는_관계가_하나입니다(meeting: MeetingInputDto) -> None:
    call = refine_call(meeting)
    challenge = LinkDraftsDto(
        (link(2, 1),),
        (),
    )
    reverse = draft(meeting, "D1", "T1", MeetingRelationKind.CHALLENGES)
    refined = assemble_relations(
        InheritedRelationsDto((), (reverse,)),
        (),
        (call,),
        (LinkOutcomeDto(challenge, None),),
        POLICY,
    )
    assert len(refined.relations) == 1


def test_다듬기가_실패한_덩어리는_초안을_그대로_내고_실패를_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS)
    call = refine_call(meeting, initial)
    refined = assemble_relations(
        InheritedRelationsDto((initial,)),
        (),
        (call,),
        (LinkOutcomeDto(None, UnitFailure.TIMEOUT),),
        POLICY,
    )
    assert (refined.relations, refined.report.failures, refined.report.inherited) == (
        (initial,),
        (UnitFailure.TIMEOUT,),
        1,
    )


def test_다듬기가_종류를_바꾸면_바꾼_수로_셉니다(meeting: MeetingInputDto) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.ADDRESSES)
    call = refine_call(meeting, initial)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, 1),), ()), None)
    refined = assemble_relations(InheritedRelationsDto((initial,)), (), (call,), (outcome,), POLICY)
    assert (refined.report.changed, refined.report.cut) == (1, 0)


def test_다듬기가_부모를_비우면_끊은_수로_셉니다(meeting: MeetingInputDto) -> None:
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS)
    call = refine_call(meeting, initial)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, None, None),), ()), None)
    refined = assemble_relations(InheritedRelationsDto((initial,)), (), (call,), (outcome,), POLICY)
    assert (refined.relations, refined.report.cut) == ((), 1)


def test_원장_초안은_판을_이번_명제의_현재_판으로_붙입니다(meeting: MeetingInputDto) -> None:
    """원장은 판 1 에서 판정했고 job 의 명제는 판 2 입니다."""
    revised = replace(
        meeting,
        proposals=tuple(
            replace(
                p,
                reference=ProposalReferenceDto(p.reference.id, 2),
                resolves=p.resolves and ProposalReferenceDto(p.resolves.id, 2),
            )
            for p in meeting.proposals
        ),
    )
    found = edge(revised, "T1", "D1", "IMPLEMENTS")
    inherited = inherit_relations({found: state(found)}, revised, POLICY)
    assert [(r.source.revision, r.target.revision) for r in inherited.drafts] == [(2, 2)]


def test_이번_job_에_없는_명제의_원장_관계는_이어받지_않습니다(meeting: MeetingInputDto) -> None:
    gone = RelationEdgeVo("999999", str(ref(meeting, "D1").id), "IMPLEMENTS")
    assert inherit_relations({gone: state(gone)}, meeting, POLICY).drafts == ()


def test_철회한_명제의_원장_관계는_이어받지_않습니다(meeting: MeetingInputDto) -> None:
    """D2 는 철회된 결정이라 job 의 현재 명제가 아닙니다."""
    retracted = edge(meeting, "T1", "D2", "IMPLEMENTS")
    assert inherit_relations({retracted: state(retracted)}, meeting, POLICY).drafts == ()


def test_사람이_기각한_쌍은_다시_만들지_않습니다(meeting: MeetingInputDto) -> None:
    rejected = edge(meeting, "T1", "D1", "IMPLEMENTS")
    inherited = inherit_relations(
        {rejected: state(rejected, human=True, status=RelationStatus.REJECTED)}, meeting, POLICY
    )
    call = refine_call(meeting)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, 1),), ()), None)
    refined = assemble_relations(inherited, (), (call,), (outcome,), POLICY)
    assert refined.relations == ()


def test_사람이_승인한_관계는_다듬기가_덮지_않습니다(meeting: MeetingInputDto) -> None:
    approved = edge(meeting, "T1", "D1", "IMPLEMENTS")
    inherited = inherit_relations(
        {approved: state(approved, human=True, status=RelationStatus.APPROVED)}, meeting, POLICY
    )
    call = refine_call(meeting)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, 3, "DETAILS"),), ()), None)
    refined = assemble_relations(inherited, (), (call,), (outcome,), POLICY)
    assert [(r.kind, r.judgment) for r in refined.relations] == [
        (MeetingRelationKind.IMPLEMENTS, RelationJudgment.PROPOSED)
    ]


def test_정의에_맞지_않는_원장_관계는_이어받지_않습니다(meeting: MeetingInputDto) -> None:
    wrong = edge(meeting, "D1", "T1", "IMPLEMENTS")
    inherited = inherit_relations({wrong: state(wrong)}, meeting, POLICY)
    assert inherited.drafts == ()


def test_입력_밖_번호의_부모_판정은_버린_수로_셉니다(meeting: MeetingInputDto) -> None:
    assert to_relations(refine_call(meeting), LinkDraftsDto((link(9, 1),), ()), POLICY) == ((), 1)


def test_부모를_따라_올라가_자기에게_닿는_관계는_버립니다(meeting: MeetingInputDto) -> None:
    """T1→T2→T3 가 승인돼 있으면 T3→T1 은 cycle 을 닫습니다. 같은 쌍 규칙에는 걸리지 않습니다."""
    approved = (
        draft(meeting, "T1", "T2", MeetingRelationKind.DETAILS),
        draft(meeting, "T2", "T3", MeetingRelationKind.DETAILS),
    )
    proposals = tuple(
        p
        for label in ("T1", "T2", "T3")
        for p in meeting.proposals
        if p.reference == ref(meeting, label)
    )
    refs = tuple(p.reference for p in proposals)
    call = LinkInputDto(meeting, LinkPurpose.REFINE, proposals, refs, refs)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(3, 1, "DETAILS"),), ()), None)
    refined = assemble_relations(
        InheritedRelationsDto((), approved), (), (call,), (outcome,), POLICY
    )
    assert (ref(meeting, "T3"), ref(meeting, "T1")) not in [
        (r.source, r.target) for r in refined.relations
    ]


def test_판단_보류한_부모는_부모_없음입니다(meeting: MeetingInputDto) -> None:
    """부모가 확실하지 않은 명제는 접지 않고 최상위 바로 아래에 둡니다."""
    uncertain = LinkDraftDto(2, 1, "IMPLEMENTS", RelationJudgment.UNCERTAIN, "약합니다.", ())
    assert to_relations(refine_call(meeting), LinkDraftsDto((uncertain,), ()), POLICY) == ((), 0)


def test_혼자인_명제마다_대표를_색인_순위로_세웁니다(meeting: MeetingInputDto) -> None:
    clusters, alone = plan_clusters(meeting, ())
    issue = ref(meeting, "I1")
    measured = [(ProposalScoreDto(issue.id, 0.9, None),) for _ in alone]
    ranked = rank_representatives(
        meeting, alone, clusters, measured, load_policies().live.retrieval
    )
    assert all(order[0] == issue for order in ranked.values())


def test_색인_질의는_명제_본문과_근거_발화입니다(meeting: MeetingInputDto) -> None:
    (probe,) = related_probes(meeting, (ref(meeting, "T1"),))
    item = next(p for p in meeting.proposals if p.reference == ref(meeting, "T1"))
    assert probe.text.startswith(item.content)


LIMITS = load_policies().meeting_analysis.relation_refinement
INTERLEAVED = ([ProposalKind.DECISION] * 10 + [ProposalKind.ACTION_ITEM]) * 30
"""결정 열 개마다 할 일 하나가 끼는 명제 330개입니다. 이웃한 할 일끼리도 가까운 대표가 다릅니다."""


def crowded(meeting: MeetingInputDto, kinds: Sequence[ProposalKind]) -> MeetingInputDto:
    """`kinds` 순서로 명제가 발화 하나씩을 근거로 이어지는 회의입니다."""
    return replace(
        meeting,
        proposals=tuple(
            MeetingProposalDto(
                ProposalReferenceDto(Tsid(1000 + n), 1),
                kind,
                f"명제 {n}",
                ProposalStatus.OPEN,
                None,
                (OriginalCitationDto(Tsid(5000 + n), CitationRole.SUPPORTS),),
            )
            for n, kind in enumerate(kinds)
        ),
        utterances=tuple(
            MeetingUtteranceDto(Tsid(5000 + n), n + 1, f"발화 {n}", None, n * 1000)
            for n in range(len(kinds))
        ),
    )


def implements(child: int, parent: int) -> MeetingRelationDto:
    return build_relation(
        POLICY,
        ProposalReferenceDto(Tsid(1000 + child), 1),
        ProposalReferenceDto(Tsid(1000 + parent), 1),
        MeetingRelationKind.IMPLEMENTS,
        RelationJudgment.UNCERTAIN,
        "초안입니다.",
        (),
    )


def test_덩어리가_상한보다_크면_다듬기_호출을_만들지_않습니다(meeting: MeetingInputDto) -> None:
    size = LIMITS.max_cluster_proposals
    big = crowded(meeting, [ProposalKind.DECISION] + [ProposalKind.ACTION_ITEM] * size)
    clusters, alone = plan_clusters(big, [implements(n, 0) for n in range(1, size + 1)])
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {})
    assert [c for c in calls if c.purpose is LinkPurpose.REFINE] == []


def test_명제_300개_회의에서_호출_하나에_싣는_명제는_정책_상한_안입니다(
    meeting: MeetingInputDto,
) -> None:
    big = crowded(meeting, INTERLEAVED)
    clusters, alone = plan_clusters(big, ())
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {})
    bound = {
        LinkPurpose.ATTACH: LIMITS.attach_batch_size + LIMITS.max_attach_parents,
        LinkPurpose.CONNECT: LIMITS.max_connect_proposals,
    }
    assert [len(c.proposals) for c in calls if len(c.proposals) > bound[c.purpose]] == []


def test_명제_300개_회의의_호출_수는_묶음과_창_수를_넘지_않습니다(meeting: MeetingInputDto) -> None:
    big = crowded(meeting, INTERLEAVED)
    clusters, alone = plan_clusters(big, ())
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {})
    batches = -(-len(alone) // LIMITS.attach_batch_size)
    windows = -(-len(clusters) // LIMITS.max_connect_proposals)
    assert len(calls) <= batches + windows


def test_검색이_고른_먼_대표도_부모_후보에_듭니다(meeting: MeetingInputDto) -> None:
    """대표가 후보 상한보다 많은 회의에서 맨 끝 할 일의 검색 1위가 맨 앞 결정입니다."""
    big = crowded(meeting, [ProposalKind.DECISION] * 80 + [ProposalKind.ACTION_ITEM])
    clusters, alone = plan_clusters(big, ())
    first = clusters[0].representative
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {alone[0]: (first,)})
    (attach,) = [c for c in calls if c.purpose is LinkPurpose.ATTACH]
    assert first in attach.parents


def test_안건이_많아도_대표끼리_잇는_호출은_상한을_넘지_않습니다(meeting: MeetingInputDto) -> None:
    size = LIMITS.max_connect_proposals
    big = crowded(meeting, ([ProposalKind.AGENDA] + [ProposalKind.DECISION]) * size)
    clusters, alone = plan_clusters(big, ())
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {})
    connects = [c for c in calls if c.purpose is LinkPurpose.CONNECT]
    assert connects and max(len(c.proposals) for c in connects) <= size


def test_안건이_많아도_모든_결정이_대표끼리_잇기에_실립니다(meeting: MeetingInputDto) -> None:
    size = LIMITS.max_connect_proposals
    big = crowded(meeting, ([ProposalKind.AGENDA] + [ProposalKind.DECISION]) * size)
    clusters, alone = plan_clusters(big, ())
    calls = build_link_inputs(big, clusters, alone, POLICY, LIMITS, {})
    children = {r for c in calls if c.purpose is LinkPurpose.CONNECT for r in c.children}
    assert len(children) == size


def test_규칙에_걸려_버린_부모_판정은_초안을_지우지_않습니다(meeting: MeetingInputDto) -> None:
    """할 일 T1 에 다른 종류끼리 DETAILS 를 내면 그 판정만 버리고 초안 T1 → D1 은 남습니다."""
    initial = draft(meeting, "T1", "D1", MeetingRelationKind.IMPLEMENTS)
    call = refine_call(meeting, initial)
    outcome = LinkOutcomeDto(LinkDraftsDto((link(2, 1, "DETAILS"),), ()), None)
    refined = assemble_relations(InheritedRelationsDto((initial,)), (), (call,), (outcome,), POLICY)
    assert refined.relations == (initial,)


def test_묶음의_뒤쪽_자식도_부모_후보_몫을_받습니다(meeting: MeetingInputDto) -> None:
    """앞쪽 자식의 가까운 대표가 상한을 다 채워도 뒤쪽 자식의 가장 가까운 대표가 실립니다."""
    kinds = (
        [ProposalKind.DECISION] * 40 + [ProposalKind.ACTION_ITEM] * 2 + [ProposalKind.DECISION] * 40
    )
    kinds[1] = ProposalKind.ACTION_ITEM
    big = crowded(meeting, kinds)
    clusters, alone = plan_clusters(big, ())
    limits = LIMITS.model_copy(update={"attach_batch_size": 8, "max_attach_parents": 10})
    calls = build_link_inputs(big, clusters, alone, POLICY, limits, {})
    (attach,) = [c for c in calls if c.purpose is LinkPurpose.ATTACH]
    nearest_to_last = ProposalReferenceDto(Tsid(1000 + 42), 1)
    assert nearest_to_last in attach.parents
