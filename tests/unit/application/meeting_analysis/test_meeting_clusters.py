"""RELATIONS 결과를 클러스터로 묶고 골격을 채우는 규칙입니다. 모델 없이 전부 코드가 정합니다."""

from dataclasses import replace
from datetime import date

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    MeetingSpeaker,
    MeetingUtterance,
    OriginalCitation,
    ProposalReference,
    SourceRead,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelation, RelationResult
from heymoa.application.dto.meeting_analysis.summary import ClusterSet, SummaryInput
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_clusters import build_clusters, split_cluster
from heymoa.application.services.meeting_relation_graph import build_relation_graph
from heymoa.application.services.meeting_skeleton import build_skeleton
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind as K
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

# 명제는 번호 순으로 발화 하나씩을 인용합니다. 안건 둘, 결정을 거쳐 붙는 할 일, 붙는 인사이트·현황,
# 열린 이슈, 관계 없는 질문, 철회 결정, 소속 없는 안건.
FACTS: tuple[tuple[str, ProposalKind, ProposalStatus, CloseReason | None], ...] = (
    ("A1", ProposalKind.AGENDA, ProposalStatus.OPEN, None),
    ("D1", ProposalKind.DECISION, ProposalStatus.OPEN, None),
    ("T1", ProposalKind.ACTION_ITEM, ProposalStatus.OPEN, None),
    ("N1", ProposalKind.INSIGHT, ProposalStatus.OPEN, None),
    ("S1", ProposalKind.STATUS_REPORT, ProposalStatus.OPEN, None),
    ("I1", ProposalKind.ISSUE, ProposalStatus.OPEN, None),
    ("Q1", ProposalKind.QUESTION, ProposalStatus.OPEN, None),
    ("X1", ProposalKind.DECISION, ProposalStatus.CLOSED, CloseReason.RETRACTED),
    ("A2", ProposalKind.AGENDA, ProposalStatus.OPEN, None),
    ("A3", ProposalKind.AGENDA, ProposalStatus.OPEN, None),
)
REF = {label: ProposalReference(Tsid(number), 1) for number, (label, *_) in enumerate(FACTS, 1)}


@pytest.fixture
def meeting() -> MeetingInput:
    return MeetingInput(
        Tsid(200),
        Tsid(201),
        SourceRead(1, 1, len(FACTS), True, True, True, True, ()),
        tuple(
            MeetingProposal(
                REF[label],
                kind,
                f"{label} 내용",
                status,
                reason,
                (OriginalCitation(Tsid(100 + number), CitationRole.SUPPORTS),),
            )
            for number, (label, kind, status, reason) in enumerate(FACTS, 1)
        ),
        tuple(
            MeetingUtterance(Tsid(100 + number), number, f"발화 {number}", None, number * 1000)
            for number in range(1, len(FACTS) + 1)
        ),
        (MeetingSpeaker("speaker-a", None),),
        date(2026, 9, 11),
        0,
        (),
        (),
    )


def relation(
    kind: K, source: str, target: str, judgment: RelationJudgment = RelationJudgment.PROPOSED
) -> MeetingRelation:
    return MeetingRelation(
        REF[source], REF[target], kind, judgment, "이유입니다.", (Tsid(100 + int(source[1])),)
    )


RELATIONS = (
    relation(K.BELONGS_TO, "D1", "A1"),
    relation(K.BELONGS_TO, "D1", "A2"),
    relation(K.EXECUTES, "D1", "T1"),
    relation(K.SUPPORTS_DECISION, "N1", "D1"),
    relation(K.REPORTS_PROGRESS, "S1", "T1"),
    relation(K.BACKGROUND, "I1", "D1", RelationJudgment.UNCERTAIN),
)


def clusters(
    meeting: MeetingInput, relations: tuple[MeetingRelation, ...] = RELATIONS
) -> ClusterSet:
    return build_clusters(
        meeting, build_relation_graph(meeting, RelationResult((), relations), None)
    )


def test_결정을_거쳐_들어온_할_일은_안건_클러스터에_속합니다(meeting: MeetingInput) -> None:
    cluster = clusters(meeting).clusters[0]
    assert (cluster.agenda, {m.proposal for m in cluster.members}) == (
        REF["A1"],
        {REF["D1"], REF["T1"], REF["N1"], REF["S1"], REF["I1"]},
    )


def test_구성원은_종류_순_뒤_발화_순입니다(meeting: MeetingInput) -> None:
    assert [m.kind for m in clusters(meeting).clusters[0].members] == [
        ProposalKind.DECISION,
        ProposalKind.ACTION_ITEM,
        ProposalKind.ISSUE,
        ProposalKind.STATUS_REPORT,
        ProposalKind.INSIGHT,
    ]


def test_관계_없는_명제와_소속_없는_안건은_마지막_묶음에_모이고_철회는_빠집니다(
    meeting: MeetingInput,
) -> None:
    last = clusters(meeting).clusters[-1]
    assert (last.agenda, last.relations, [m.proposal for m in last.members]) == (
        None,
        (),
        [REF["A2"], REF["A3"], REF["Q1"]],
    )


def test_원장의_resolves_링크는_질문을_해결_명제와_같은_묶음에_둡니다(
    meeting: MeetingInput,
) -> None:
    resolved = replace(
        meeting,
        proposals=tuple(
            replace(p, resolves=REF["Q1"]) if p.reference == REF["D1"] else p
            for p in meeting.proposals
        ),
    )
    first = clusters(resolved).clusters[0]
    assert REF["Q1"] in {m.proposal for m in first.members}


def test_다중_소속은_첫_안건에_두고_나머지_안건이_also_로_남깁니다(meeting: MeetingInput) -> None:
    second = replace(meeting, proposals=(*meeting.proposals[:-2],))
    with_member = (*RELATIONS, relation(K.BELONGS_TO, "Q1", "A2"))
    result = clusters(replace(second, proposals=meeting.proposals), with_member)
    assert [(c.agenda, c.also) for c in result.clusters] == [
        (REF["A1"], ()),
        (REF["A2"], (REF["D1"],)),
        (None, ()),
    ]


def test_UNCERTAIN_관계로만_들어온_구성원은_표시되고_관계_없는_묶음은_표시가_없습니다(
    meeting: MeetingInput,
) -> None:
    result = clusters(meeting)
    members = {m.proposal: m.uncertain for c in result.clusters for m in c.members}
    assert (members[REF["I1"]], members[REF["D1"]], members[REF["Q1"]]) == (True, False, False)


def test_뿌리_없는_성분은_안건_뒤에_번호만_받습니다(meeting: MeetingInput) -> None:
    rootless = (relation(K.EXECUTES, "D1", "T1"), relation(K.BELONGS_TO, "Q1", "A2"))
    result = clusters(meeting, rootless)
    assert [
        (c.ordinal, c.agenda, c.signals.agenda_sequence, len(c.relations)) for c in result.clusters
    ] == [
        (1, REF["A2"], 9, 1),
        (2, None, None, 1),
        (3, None, None, 0),
    ]


def test_클러스터_신호는_결론과_미결을_셉니다(meeting: MeetingInput) -> None:
    signals = clusters(meeting).clusters[0].signals
    assert (signals.proposals, signals.conclusions, signals.open, signals.agenda_sequence) == (
        5,
        2,
        1,
        1,
    )


def test_골격은_인사이트를_결정_밑에_현황을_할_일_밑에_앉힙니다(meeting: MeetingInput) -> None:
    cluster = clusters(meeting).clusters[0]
    slots = build_skeleton(meeting, cluster).slots
    assert (slots.decisions[0].insights, slots.actions[0].progress, slots.observations) == (
        (REF["N1"],),
        (REF["S1"],),
        (),
    )


def test_자리_없는_현황은_observations_에_남습니다(meeting: MeetingInput) -> None:
    to_decision = tuple(
        relation(K.REPORTS_PROGRESS, "S1", "D1") if r.source == REF["S1"] else r for r in RELATIONS
    )
    cluster = clusters(meeting, to_decision).clusters[0]
    assert build_skeleton(meeting, cluster).slots.observations == (REF["S1"],)


def test_미결은_열린_질문_이슈의_참조입니다(meeting: MeetingInput) -> None:
    cluster = clusters(meeting).clusters[0]
    skeleton = build_skeleton(meeting, cluster)
    assert (skeleton.open, skeleton.slots.issues[0].background) == ((REF["I1"],), (REF["D1"],))


def test_같은_입력이면_관계_순서와_무관하게_같은_출력입니다(meeting: MeetingInput) -> None:
    assert clusters(meeting) == clusters(meeting, tuple(reversed(RELATIONS)))


def test_가운데는_안건이_있으면_안건이고_없으면_관계가_가장_많은_결정_이슈입니다(
    meeting: MeetingInput,
) -> None:
    rootless = (
        relation(K.EXECUTES, "D1", "T1"),
        relation(K.SUPPORTS_DECISION, "N1", "D1"),
        relation(K.BACKGROUND, "I1", "D1"),
    )
    rooted, free = clusters(meeting), clusters(meeting, rootless)
    assert (rooted.clusters[0].center, free.clusters[0].center, free.clusters[-1].center) == (
        REF["A1"],
        REF["D1"],
        None,
    )


def test_큰_묶음을_나누면_같은_안건이_뿌리로_남고_가로지르는_관계는_빠집니다(
    meeting: MeetingInput,
) -> None:
    graph = build_relation_graph(meeting, RelationResult((), RELATIONS), None)
    clustering = build_clusters(meeting, graph)
    inputs = SummaryInput(meeting, graph.result, clustering, frozenset({1}))
    parent = clustering.clusters[0]
    children = split_cluster(
        inputs, parent, ((REF["D1"], REF["N1"]), (REF["T1"], REF["S1"], REF["I1"])), 1
    )
    assert [
        (c.ordinal, c.agenda, [m.proposal for m in c.members], len(c.relations)) for c in children
    ] == [
        (1, REF["A1"], [REF["D1"], REF["N1"]], 2),
        (2, REF["A1"], [REF["T1"], REF["I1"], REF["S1"]], 1),
    ]


def test_구성원을_빠짐없이_덮지_않는_분할은_거절합니다(meeting: MeetingInput) -> None:
    graph = build_relation_graph(meeting, RelationResult((), RELATIONS), None)
    clustering = build_clusters(meeting, graph)
    inputs = SummaryInput(meeting, graph.result, clustering)
    with pytest.raises(ValueError, match="빠짐없이"):
        split_cluster(inputs, clustering.clusters[0], ((REF["D1"],), (REF["T1"],)), 1)
