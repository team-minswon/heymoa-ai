from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.relations import RelateAnswerDto, RelateCellDto, Stance
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.live_link.relation_link import (
    build_relate_request,
    to_reason_edges,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from tests.unit.application.live_link.test_relation_candidates import POLICY

K = ProposalKind


def _p(kind: ProposalKind, at: int) -> SettleProposalDto:
    return SettleProposalDto(new_tsid(), kind, "본문", (at,), "", "")


DECISION, INSIGHT, OTHER = _p(K.DECISION, 20), _p(K.INSIGHT, 10), _p(K.ISSUE, 5)
REQUEST = build_relate_request([DECISION], [INSIGHT, OTHER], {DECISION.id: (INSIGHT.id,)})


def _edges(*cells: RelateCellDto) -> tuple[tuple[object, object], ...]:
    return to_reason_edges(REQUEST, RelateAnswerDto(cells), POLICY)


def test_요청에는_후보가_있는_새_명제와_그_후보만_근거_순서로_싣는다() -> None:
    assert [p.id for p in REQUEST.proposals] == [INSIGHT.id, DECISION.id]


def test_유리하면_이유에서_결정으로_잇는다() -> None:
    assert _edges(RelateCellDto(DECISION.id, INSIGHT.id, Stance.FOR)) == (
        (INSIGHT.id, DECISION.id),
    )


def test_불리하면_잇지_않는다() -> None:
    assert _edges(RelateCellDto(DECISION.id, INSIGHT.id, Stance.AGAINST)) == ()


def test_후보_밖을_고르면_그_칸만_버린다() -> None:
    assert _edges(RelateCellDto(DECISION.id, OTHER.id, Stance.FOR)) == ()


def test_새_명제가_이유여도_이유에서_결정으로_잇는다() -> None:
    request = build_relate_request([INSIGHT], [DECISION], {INSIGHT.id: (DECISION.id,)})
    answer = RelateAnswerDto((RelateCellDto(INSIGHT.id, DECISION.id, Stance.FOR),))
    assert to_reason_edges(request, answer, POLICY) == ((INSIGHT.id, DECISION.id),)


def test_둘_다_새_명제라_서로를_고르면_간선은_하나다() -> None:
    """원장에 같은 관계를 두 번 제안하지 않습니다."""
    both = build_relate_request(
        [DECISION, INSIGHT], [], {DECISION.id: (INSIGHT.id,), INSIGHT.id: (DECISION.id,)}
    )
    answer = RelateAnswerDto(
        (
            RelateCellDto(DECISION.id, INSIGHT.id, Stance.FOR),
            RelateCellDto(INSIGHT.id, DECISION.id, Stance.FOR),
        )
    )
    assert to_reason_edges(both, answer, POLICY) == ((INSIGHT.id, DECISION.id),)
