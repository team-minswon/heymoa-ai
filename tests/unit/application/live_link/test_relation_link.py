import pytest

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateAnswerDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.live_link.relation_request import (
    build_relate_request,
    to_relation_edges,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().relations
K = ProposalKind


def _p(kind: ProposalKind, at: int) -> SettleProposalDto:
    return SettleProposalDto(new_tsid(), kind, "본문", (at,), "", "")


@pytest.mark.parametrize(
    ("kind", "source_kind", "target_kind"),
    [
        ("SUPPORTS", K.INSIGHT, K.DECISION),
        ("CHALLENGES", K.ISSUE, K.DECISION),
        ("EXPLAINS", K.INSIGHT, K.STATUS_REPORT),
        ("ADDRESSES", K.INSIGHT, K.QUESTION),
        ("IMPLEMENTS", K.ACTION_ITEM, K.DECISION),
        ("DETAILS", K.DECISION, K.DECISION),
        ("UPDATES", K.STATUS_REPORT, K.ACTION_ITEM),
    ],
)
def test_일곱_종류의_후보를_같은_방향과_종류로_되돌린다(
    kind: str, source_kind: ProposalKind, target_kind: ProposalKind
) -> None:
    source, target = _p(source_kind, 20), _p(target_kind, 10)
    request = build_relate_request([source], [target], {source.id: (target.id,)}, POLICY)
    edge = RelationEdgeVo(str(source.id), str(target.id), kind)
    assert to_relation_edges(request, RelateAnswerDto((edge,))) == (edge,)


def test_검색_밖_명제는_입력에_싣지_않는다() -> None:
    source, target, outside = _p(K.INSIGHT, 20), _p(K.DECISION, 10), _p(K.ISSUE, 1)
    request = build_relate_request([source], [target, outside], {source.id: (target.id,)}, POLICY)
    assert [p.id for p in request.proposals] == [target.id, source.id]


def test_두_새_명제가_서로_검색돼도_같은_종류와_방향은_한_번만_묻는다() -> None:
    source, target = _p(K.INSIGHT, 20), _p(K.DECISION, 10)
    request = build_relate_request(
        [source, target], [], {source.id: (target.id,), target.id: (source.id,)}, POLICY
    )
    edges = [c.edge for c in request.candidates]
    assert len(edges) == len(set(edges))


def test_다른_종류의_명제를_구체화로_잇지_않는다() -> None:
    source, target = _p(K.INSIGHT, 20), _p(K.DECISION, 10)
    request = build_relate_request([source], [target], {source.id: (target.id,)}, POLICY)
    assert (
        to_relation_edges(
            request, RelateAnswerDto((RelationEdgeVo(str(source.id), str(target.id), "DETAILS"),))
        )
        == ()
    )


def test_후보_밖_끝점과_반대_방향은_저장하지_않는다() -> None:
    source, target = _p(K.INSIGHT, 20), _p(K.DECISION, 10)
    request = build_relate_request([source], [target], {source.id: (target.id,)}, POLICY)
    answer = RelateAnswerDto(
        (
            RelationEdgeVo(str(new_tsid()), str(target.id), "SUPPORTS"),
            RelationEdgeVo(str(target.id), str(source.id), "SUPPORTS"),
        )
    )
    assert to_relation_edges(request, answer) == ()


def test_자기_연결과_모르는_후보는_묻지_않는다() -> None:
    source = _p(K.INSIGHT, 20)
    request = build_relate_request([source], [], {source.id: (source.id, new_tsid())}, POLICY)
    assert request.candidates == ()


def test_종류마다_후보는_여섯_개이며_선택은_원래_순서의_둘까지다() -> None:
    source = _p(K.INSIGHT, 20)
    targets = [_p(K.DECISION, n) for n in range(8)]
    request = build_relate_request(
        [source], targets, {source.id: tuple(p.id for p in targets)}, POLICY
    )
    candidates = [c.edge for c in request.candidates if c.edge.kind == "SUPPORTS"]
    assert len(candidates) == 6
    assert to_relation_edges(request, RelateAnswerDto(tuple(reversed(candidates)))) == tuple(
        candidates[:2]
    )


def test_선택_상한은_새_명제마다_따로_적용한다() -> None:
    sources = [_p(K.INSIGHT, 20), _p(K.ISSUE, 21)]
    targets = [_p(K.DECISION, n) for n in range(3)]
    request = build_relate_request(
        sources, targets, {s.id: tuple(p.id for p in targets) for s in sources}, POLICY
    )
    selected = tuple(c.edge for c in request.candidates if c.edge.kind == "SUPPORTS")
    assert to_relation_edges(request, RelateAnswerDto(selected)) == tuple(
        RelationEdgeVo(str(s.id), str(t.id), "SUPPORTS") for s in sources for t in targets[:2]
    )


def test_관계별_선택_상한은_서로_차감하지_않는다() -> None:
    source = _p(K.INSIGHT, 20)
    targets = [_p(K.DECISION, n) for n in range(3)]
    request = build_relate_request(
        [source], targets, {source.id: tuple(p.id for p in targets)}, POLICY
    )
    selected = tuple(c.edge for c in request.candidates)
    assert to_relation_edges(request, RelateAnswerDto(selected)) == tuple(
        RelationEdgeVo(str(source.id), str(t.id), kind)
        for kind in ("SUPPORTS", "CHALLENGES")
        for t in targets[:2]
    )
