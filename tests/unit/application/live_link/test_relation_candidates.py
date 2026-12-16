from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto, SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.policies.agendas import RelationCandidatePolicy
from heymoa.application.services.live_link.relation_candidates import pick_candidates
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

RELATIONS = load_policies().relations
K = ProposalKind
POLICY = RelationCandidatePolicy(
    sources=frozenset({K.INSIGHT, K.STATUS_REPORT, K.ISSUE}),
    targets=frozenset({K.DECISION}),
    near_sequences=60,
    agenda_groups=1,
    retrieved=2,
    max_candidates=30,
    semantic_weight=0.5,
    distance_weight=0.25,
    near_bonus=0.25,
    kind_bonus={K.INSIGHT: 0.5},
)
NONE = NoteAgendasDto(None, ())


def _p(kind: ProposalKind, at: int) -> SettleProposalDto:
    return SettleProposalDto(new_tsid(), kind, "본문", (at,), "", "")


def _agenda(*members: SettleProposalDto) -> NoteAgendasDto:
    return NoteAgendasDto(
        10, (AgendaDto(new_tsid(), None, "안건", False, tuple(m.id for m in members)),)
    )


def test_같은_창의_새_명제는_종류가_이어지면_후보다() -> None:
    decision, insight = _p(K.DECISION, 100), _p(K.INSIGHT, 99)
    assert pick_candidates([decision, insight], [], {}, NONE, POLICY, RELATIONS)[decision.id] == (
        insight.id,
    )


def test_종류가_이어지지_않는_쌍은_후보가_아니다() -> None:
    a, b = _p(K.INSIGHT, 100), _p(K.STATUS_REPORT, 101)
    assert pick_candidates([a, b], [], {}, NONE, POLICY, RELATIONS) == {}


def test_가까운_직전_안건의_소속을_싣는다() -> None:
    decision = _p(K.DECISION, 300)
    close, far = _p(K.INSIGHT, 10), _p(K.ISSUE, 20)
    agendas = NoteAgendasDto(
        200,
        (
            AgendaDto(new_tsid(), None, "가까운", False, (close.id,)),
            AgendaDto(new_tsid(), None, "먼", False, (far.id,)),
        ),
    )
    sims: dict[Tsid, dict[Tsid, float]] = {decision.id: {close.id: 0.9, far.id: 0.1}}
    policy = POLICY.model_copy(update={"retrieved": 0})
    assert pick_candidates([decision], [close, far], sims, agendas, policy, RELATIONS)[
        decision.id
    ] == (close.id,)


def test_가중치_검색은_상위_몇_개만_싣는다() -> None:
    decision = _p(K.DECISION, 500)
    pool = [_p(K.STATUS_REPORT, at) for at in (10, 20, 30, 40)]
    sims: dict[Tsid, dict[Tsid, float]] = {
        decision.id: {p.id: s for p, s in zip(pool, (0.9, 0.1, 0.8, 0.2), strict=True)}
    }
    picked = pick_candidates([decision], pool, sims, NONE, POLICY, RELATIONS)[decision.id]
    assert set(picked) == {pool[0].id, pool[2].id}


def test_후보는_정책_상한까지만_싣는다() -> None:
    """같은 창에 이을 수 있는 명제가 넘치는 구간에서 입력을 묶습니다."""
    decision = _p(K.DECISION, 500)
    window = [_p(K.INSIGHT, 500 - n) for n in range(1, 6)]
    policy = POLICY.model_copy(update={"max_candidates": 3})
    assert (
        len(pick_candidates([decision, *window], [], {}, NONE, policy, RELATIONS)[decision.id]) == 3
    )


def test_같은_창_가산은_뒤에_있는_먼_명제에_붙지_않는다() -> None:
    """임베딩이 늦은 새 사실보다 근거가 한참 뒤인 결정이 가까운 결정을 밀어내지 않습니다."""
    fact = _p(K.STATUS_REPORT, 10)
    near, later = _p(K.DECISION, 40), _p(K.DECISION, 1000)
    sims: dict[Tsid, dict[Tsid, float]] = {fact.id: {near.id: 0.5, later.id: 0.5}}
    policy = POLICY.model_copy(update={"retrieved": 1, "distance_weight": 0.0})
    assert pick_candidates([fact], [later, near], sims, NONE, policy, RELATIONS)[fact.id] == (
        near.id,
    )


def test_결정_뒤에_나온_위험이나_근거도_후보다() -> None:
    decision, after = _p(K.DECISION, 100), _p(K.INSIGHT, 101)
    assert pick_candidates([decision, after], [], {}, NONE, POLICY, RELATIONS)[decision.id] == (
        after.id,
    )


def test_결정과_근거_줄이_같은_사실은_후보다() -> None:
    """한 발화에서 사실과 결정이 함께 나온 경우입니다."""
    decision, same = _p(K.DECISION, 100), _p(K.INSIGHT, 100)
    assert pick_candidates([decision, same], [], {}, NONE, POLICY, RELATIONS)[decision.id] == (
        same.id,
    )


def test_관계가_불가능한_질문끼리는_검색_상한을_차지하지_않는다() -> None:
    questions = [_p(K.QUESTION, 100 + n) for n in range(31)]
    answer = _p(K.INSIGHT, 1)
    policy = load_policies().agendas.relation_candidates
    picked = pick_candidates(questions, [answer], {}, NONE, policy, RELATIONS)
    assert picked == {q.id: (answer.id,) for q in questions}
