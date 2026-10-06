from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.candidates import (
    CandidateScope,
    build_questions,
    compose_candidates,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

_KINDS = {
    "new": ProposalKind.ACTION_ITEM,
    "same-cycle": ProposalKind.DECISION,
    "same-segment": ProposalKind.ISSUE,
    "insight": ProposalKind.INSIGHT,
    **{f"far-{index}": ProposalKind.DECISION for index in range(20)},
}


def _policy(**changes: object) -> RelationPolicy:
    return load_policies().relations.model_copy(update=changes)


def test_가까운_범위는_검색_순위와_관계없이_앞에_둡니다() -> None:
    scope = CandidateScope(["same-cycle"], ["same-segment"], ["far-0"])
    assert compose_candidates("new", ProposalKind.ACTION_ITEM, scope, _KINDS, _policy())[:2] == (
        "same-cycle",
        "same-segment",
    )


def test_검색_결과는_정한_수까지만_더합니다() -> None:
    scope = CandidateScope([], [], [f"far-{index}" for index in range(20)])
    policy = _policy(retrieval_candidates=3)
    assert len(compose_candidates("new", ProposalKind.ACTION_ITEM, scope, _KINDS, policy)) == 3


def test_출발_종류가_가리킬_수_없는_명제와_자기_자신은_뺍니다() -> None:
    scope = CandidateScope(["new", "insight"], [], [])
    assert compose_candidates("new", ProposalKind.ACTION_ITEM, scope, _KINDS, _policy()) == ()


def test_모든_질문의_후보가_비면_묻지_않습니다() -> None:
    assert build_questions(ProposalKind.ACTION_ITEM, [], _KINDS, _policy()) == ()


def test_질문은_출발할_수_없는_종류에_만들지_않습니다() -> None:
    assert build_questions(ProposalKind.QUESTION, ["same-cycle"], _KINDS, _policy()) == ()


def test_질문마다_도착_종류가_맞는_후보만_묶습니다() -> None:
    questions = build_questions(
        ProposalKind.ACTION_ITEM, ["same-cycle", "same-segment"], _KINDS, _policy()
    )
    assert {
        question.relation: question.candidates for question in questions if question.candidates
    } == {
        "ADDRESSES": ("same-segment",),
        "IMPLEMENTS": ("same-cycle",),
    }


def test_가리킬_수_없는_검색_결과는_검색_칸을_차지하지_않습니다() -> None:
    scope = CandidateScope([], [], ["insight", "far-0"])
    policy = _policy(retrieval_candidates=1)
    assert compose_candidates("new", ProposalKind.ACTION_ITEM, scope, _KINDS, policy) == ("far-0",)


def test_가까운_범위가_상한을_넘어도_검색_몫은_남깁니다() -> None:
    near = [f"far-{index}" for index in range(10)]
    scope = CandidateScope(near, [], ["far-15", "far-16"])
    policy = _policy(max_candidates=5, retrieval_candidates=2)
    assert compose_candidates("new", ProposalKind.ACTION_ITEM, scope, _KINDS, policy)[-2:] == (
        "far-15",
        "far-16",
    )


def test_출발_명제와_이미_이어진_명제는_뺍니다() -> None:
    """같은 쌍에 관계를 하나만 둡니다. 이어진 방향은 보지 않습니다."""
    scope = CandidateScope(["same-cycle"], [], ["far-0"])
    found = compose_candidates(
        "new", ProposalKind.ACTION_ITEM, scope, _KINDS, _policy(), linked=frozenset({"far-0"})
    )
    assert found == ("same-cycle",)
