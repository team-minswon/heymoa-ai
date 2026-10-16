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
REQUEST = build_relate_request([DECISION], [INSIGHT, OTHER], {DECISION.id: (INSIGHT.id,)}, POLICY)


def _edges(*cells: RelateCellDto) -> tuple[tuple[object, object], ...]:
    return to_reason_edges(REQUEST, RelateAnswerDto(cells))


def test_요청에는_결정과_그_후보만_근거_순서로_싣는다() -> None:
    assert [p.id for p in REQUEST.proposals] == [INSIGHT.id, DECISION.id]


def test_유리하면_이유에서_결정으로_잇는다() -> None:
    assert _edges(RelateCellDto(DECISION.id, INSIGHT.id, Stance.FOR)) == (
        (INSIGHT.id, DECISION.id),
    )


def test_선택의_단점이면_잇지_않는다() -> None:
    assert _edges(RelateCellDto(DECISION.id, INSIGHT.id, Stance.AGAINST)) == ()


def test_후보_밖을_고르면_그_칸만_버린다() -> None:
    assert _edges(RelateCellDto(DECISION.id, OTHER.id, Stance.FOR)) == ()


def test_새_사실의_후보로_걸린_옛_결정도_결정_기준_한_줄이다() -> None:
    request = build_relate_request([INSIGHT], [DECISION], {INSIGHT.id: (DECISION.id,)}, POLICY)
    assert dict(request.candidates) == {DECISION.id: (INSIGHT.id,)}


def test_둘_다_새_명제라_서로를_후보로_가져도_쌍은_한_번만_싣는다() -> None:
    """새 명제 기준으로 물으면 같은 쌍을 두 번 묻습니다."""
    both = build_relate_request(
        [DECISION, INSIGHT], [], {DECISION.id: (INSIGHT.id,), INSIGHT.id: (DECISION.id,)}, POLICY
    )
    assert dict(both.candidates) == {DECISION.id: (INSIGHT.id,)}


def test_결정의_사실은_근거_순서다() -> None:
    early, late = _p(K.INSIGHT, 3), _p(K.STATUS_REPORT, 15)
    request = build_relate_request(
        [DECISION], [late, early], {DECISION.id: (late.id, early.id)}, POLICY
    )
    assert request.candidates[DECISION.id] == (early.id, late.id)


SECOND = _p(K.DECISION, 30)
SHARED = build_relate_request(
    [DECISION, SECOND], [INSIGHT], {DECISION.id: (INSIGHT.id,), SECOND.id: (INSIGHT.id,)}, POLICY
)


def test_같은_사실이_두_결정의_후보면_두_줄에_다_싣는다() -> None:
    assert dict(SHARED.candidates) == {DECISION.id: (INSIGHT.id,), SECOND.id: (INSIGHT.id,)}


def test_두_결정이_나눠_가진_사실은_명제_목록에_한_번만_싣는다() -> None:
    """겹쳐 실으면 같은 명제가 번호 둘을 받습니다."""
    assert [p.id for p in SHARED.proposals] == [INSIGHT.id, DECISION.id, SECOND.id]


def test_다른_결정의_후보_사실을_고르면_그_칸만_버린다() -> None:
    request = build_relate_request(
        [DECISION, SECOND],
        [INSIGHT, OTHER],
        {DECISION.id: (INSIGHT.id,), SECOND.id: (OTHER.id,)},
        POLICY,
    )
    answer = RelateAnswerDto((RelateCellDto(DECISION.id, OTHER.id, Stance.FOR),))
    assert to_reason_edges(request, answer) == ()


def test_사실끼리만_후보로_오면_실을_결정이_없다() -> None:
    assert (
        build_relate_request([INSIGHT], [OTHER], {INSIGHT.id: (OTHER.id,)}, POLICY).candidates == {}
    )


def test_결정으로_다시_묶어도_후보_상한을_넘지_않고_가까운_사실을_남긴다() -> None:
    """새 명제마다 상한을 지켜도 결정 기준으로 합치면 한 줄에 넘치게 모입니다."""
    facts = [_p(K.INSIGHT, at) for at in range(1, 6)]
    policy = POLICY.model_copy(update={"max_candidates": 2})
    request = build_relate_request(facts, [DECISION], {f.id: (DECISION.id,) for f in facts}, policy)
    assert request.candidates[DECISION.id] == (facts[3].id, facts[4].id)
