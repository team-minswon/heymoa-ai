"""선별 뒤 관계 그래프의 검증·정렬·차수 상한입니다. 모델 없이 전부 코드가 정합니다."""

from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    MeetingUtterance,
    OriginalCitation,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelation, RelationResult
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import RelationGraphPolicy
from heymoa.application.services.meeting_references import resolve_citations, resolve_label
from heymoa.application.services.meeting_relation_graph import build_relation_graph
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

POLICY = RelationGraphPolicy(
    max_progress_targets=2,
    max_supported_decisions=2,
    max_agenda_memberships=1,
    max_resolvers=1,
    max_explanations=1,
)


@pytest.fixture
def graph_meeting(meeting: MeetingInput) -> MeetingInput:
    """기본 fixture(I1·D1·T1~T3·D2·Q1)에 안건 A1, 현황 S1, 인사이트 N1 을 더합니다.

    발화 5·6·7 이 각각 A1·S1·N1 의 근거이고, T1 의 근거는 발화 2 입니다.
    """
    facts = (
        (ProposalKind.AGENDA, "조회 성능 개선을 논의합니다."),
        (ProposalKind.STATUS_REPORT, "캐시를 적용했지만 효과는 아직 확인하지 못했습니다."),
        (ProposalKind.INSIGHT, "반복 조회가 병목이라는 관찰이 캐시 도입의 근거입니다."),
    )
    added = tuple(
        MeetingProposal(
            ProposalReference(Tsid(8 + index), 1),
            kind,
            content,
            ProposalStatus.OPEN,
            None,
            (OriginalCitation(Tsid(105 + index), CitationRole.SUPPORTS),),
        )
        for index, (kind, content) in enumerate(facts)
    )
    return replace(
        meeting,
        proposals=(*meeting.proposals, *added),
        utterances=(
            *meeting.utterances,
            *(
                MeetingUtterance(Tsid(105 + index), 5 + index, content, None, (5 + index) * 1000)
                for index, (_, content) in enumerate(facts)
            ),
        ),
    )


def relation(
    meeting: MeetingInput,
    kind: MeetingRelationKind,
    source: str,
    target: str,
    citations: tuple[int, ...],
    judgment: RelationJudgment = RelationJudgment.PROPOSED,
) -> MeetingRelation:
    return MeetingRelation(
        resolve_label(meeting, source),
        resolve_label(meeting, target),
        kind,
        judgment,
        "관계 이유입니다.",
        resolve_citations(meeting, citations),
    )


def test_근거가_끝점과_겹치는_관계가_앞에_섭니다(graph_meeting: MeetingInput) -> None:
    """T1 의 근거는 발화 2 입니다. 발화 2 를 인용한 관계가 발화 4 를 인용한 관계보다 앞입니다."""
    far = relation(graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T2", (4,))
    near = relation(graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T1", (2,))
    graph = build_relation_graph(graph_meeting, RelationResult((), (far, near)), None)
    assert graph.result.relations == (near, far)


def test_같은_겹침이면_제안이_불확실보다_앞입니다(graph_meeting: MeetingInput) -> None:
    """둘 다 D1 의 근거인 발화 1 을 인용해 겹침이 같습니다."""
    unsure = relation(
        graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T2", (1,), RelationJudgment.UNCERTAIN
    )
    sure = relation(graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T3", (1,))
    graph = build_relation_graph(graph_meeting, RelationResult((), (unsure, sure)), None)
    assert graph.result.relations == (sure, unsure)


def test_차수_상한을_넘으면_순위_낮은_것부터_내리고_사유를_남깁니다(
    graph_meeting: MeetingInput,
) -> None:
    """현황 S1 이 셋의 진행을 보고하는데 상한이 둘입니다. 근거가 끝점과 안 겹치는 D1 쪽이 빠지고,
    남은 둘은 발화 순(I1 의 근거 1, T1 의 근거 2)으로 섭니다."""
    reports = (
        relation(graph_meeting, MeetingRelationKind.REPORTS_PROGRESS, "S1", "D1", (4,)),
        relation(graph_meeting, MeetingRelationKind.REPORTS_PROGRESS, "S1", "T1", (2,)),
        relation(graph_meeting, MeetingRelationKind.REPORTS_PROGRESS, "S1", "I1", (1,)),
    )
    graph = build_relation_graph(graph_meeting, RelationResult((), reports), POLICY)
    assert (
        [r.target for r in graph.result.relations],
        [c.reason for c in graph.dropped],
    ) == (
        [reports[2].target, reports[1].target],
        ["출발 명제 하나의 차수 상한 2 을 넘었습니다"],
    )


def test_정책이_없으면_상한을_두지_않습니다(graph_meeting: MeetingInput) -> None:
    reports = tuple(
        relation(graph_meeting, MeetingRelationKind.REPORTS_PROGRESS, "S1", target, (6,))
        for target in ("D1", "T1", "I1")
    )
    graph = build_relation_graph(graph_meeting, RelationResult((), reports), None)
    assert (len(graph.result.relations), graph.dropped) == (3, ())


def test_이슈와_결정의_왕복은_정상이라_표시만_합니다(graph_meeting: MeetingInput) -> None:
    background = relation(graph_meeting, MeetingRelationKind.BACKGROUND, "I1", "D1", (1,))
    resolves = relation(graph_meeting, MeetingRelationKind.RESOLVES, "D1", "I1", (2,))
    graph = build_relation_graph(graph_meeting, RelationResult((), (background, resolves)), None)
    assert (len(graph.result.relations), graph.round_trips) == (
        2,
        ((background.source, background.target),),
    )


def test_cycle_을_닫는_관계는_순위가_낮은_쪽을_사유와_함께_내립니다(
    graph_meeting: MeetingInput,
) -> None:
    """어휘가 cycle 을 못 만들게 설계하는 대신 여기서 내립니다. 관계 하나 때문에 영역이 죽지 않습니다."""
    forward = relation(graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T1", (2,))
    backward = relation(
        graph_meeting, MeetingRelationKind.EXECUTES, "T1", "D1", (2,), RelationJudgment.UNCERTAIN
    )
    graph = build_relation_graph(graph_meeting, RelationResult((), (backward, forward)), None)
    assert (graph.result.relations, [d.reason for d in graph.dropped]) == (
        (forward,),
        ["먼저 채택한 관계와 cycle 을 이루어 내렸습니다"],
    )


def test_세_관계가_도는_cycle_도_마지막_하나만_내립니다(graph_meeting: MeetingInput) -> None:
    chain = (
        relation(graph_meeting, MeetingRelationKind.EXECUTES, "D1", "T1", (2,)),
        relation(graph_meeting, MeetingRelationKind.REPORTS_PROGRESS, "S1", "D1", (6,)),
        relation(
            graph_meeting,
            MeetingRelationKind.EXECUTES,
            "T1",
            "S1",
            (2,),
            RelationJudgment.UNCERTAIN,
        ),
    )
    graph = build_relation_graph(graph_meeting, RelationResult((), chain), None)
    assert (len(graph.result.relations), len(graph.dropped)) == (2, 1)


def test_아무_명제도_속하지_않은_안건을_표시합니다(graph_meeting: MeetingInput) -> None:
    graph = build_relation_graph(graph_meeting, RelationResult((), ()), None)
    assert graph.orphan_agendas == (resolve_label(graph_meeting, "A1"),)


def test_해결과_설명은_도착_명제_기준으로_상한을_겁니다(graph_meeting: MeetingInput) -> None:
    """이슈·질문 하나가 받는 해결·설명의 수입니다. 출발 기준이면 결정마다 따로 세어 상한이 안 걸립니다."""
    resolves = (
        relation(graph_meeting, MeetingRelationKind.RESOLVES, "D1", "Q1", (3,)),
        relation(
            graph_meeting,
            MeetingRelationKind.RESOLVES,
            "D2",
            "Q1",
            (3,),
            RelationJudgment.UNCERTAIN,
        ),
    )
    graph = build_relation_graph(graph_meeting, RelationResult((), resolves), POLICY)
    assert (graph.result.relations, [d.reason for d in graph.dropped]) == (
        (resolves[0],),
        ["도착 명제 하나의 차수 상한 1 을 넘었습니다"],
    )
