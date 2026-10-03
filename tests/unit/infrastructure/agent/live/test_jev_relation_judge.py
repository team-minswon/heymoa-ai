"""관계 판정을 Jev 물음으로: 문턱 이상만, 점수 순으로, 관계마다 상한까지."""

from collections.abc import Mapping, Sequence

import pytest

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.judge import (
    JudgeQuestion,
    JudgeUnavailableError,
    PropositionJudge,
)
from heymoa.application.interfaces.relations import RelationJudgeError
from heymoa.application.services.relations.candidates import build_questions
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.policies.loading import load_policies

_POLICY = load_policies().relations
_KINDS = {"a1": ProposalKind.ACTION_ITEM, "d1": ProposalKind.DECISION, "d2": ProposalKind.DECISION}


class _Scores(PropositionJudge):
    def __init__(self, scores: Mapping[str, float] | None) -> None:
        self._scores = scores
        self.questions: list[str] = []
        self.states: list[Mapping[str, JsonValue]] = []

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        self.states.append(state)
        self.questions += [q.key for q in questions]
        if self._scores is None:
            raise JudgeUnavailableError("down")
        return {q.key: self._scores.get(q.key, 0.0) for q in questions}


def _query() -> RelationQueryDto:
    questions = build_questions(ProposalKind.ACTION_ITEM, ["d1", "d2"], _KINDS, _POLICY)
    return RelationQueryDto(
        Tsid(1),
        ProposalKind.ACTION_ITEM,
        "캐시 교체",
        "발화",
        (),
        questions,
        {"d1": "캐시를 바꿉니다", "d2": "배포를 미룹니다"},
    )


async def test_관계_후보마다_물음_하나를_한_호출에_싣습니다() -> None:
    query = _query()
    judge = _Scores({})

    await JevRelationJudge(judge, threshold=0.3).judge_relations(query)

    expected = [
        f"{q.relation}__{n}" for q in query.questions for n in range(1, len(q.candidates) + 1)
    ]
    assert judge.questions == expected
    assert len(judge.states) == 1


def _asked(query: RelationQueryDto) -> tuple[str, int]:
    """후보가 있는 관계와 그 상한입니다."""
    question = next(q for q in query.questions if q.candidates)
    return question.relation, question.rule.max_targets


async def test_문턱_이상만_점수_순으로_상한까지_고릅니다() -> None:
    query = _query()
    relation, limit = _asked(query)
    judge = _Scores({f"{relation}__1": 0.4, f"{relation}__2": 0.9})

    answers = await JevRelationJudge(judge, threshold=0.3).judge_relations(query)

    assert answers[relation] == [2, 1][:limit]


async def test_문턱_아래는_관계가_아닙니다() -> None:
    query = _query()
    relation, _ = _asked(query)
    judge = _Scores({f"{relation}__1": 0.29})

    answers = await JevRelationJudge(judge, threshold=0.3).judge_relations(query)

    assert answers[relation] == []


async def test_판정자가_답하지_못하면_관계_판정_실패입니다() -> None:
    with pytest.raises(RelationJudgeError):
        await JevRelationJudge(_Scores(None), threshold=0.3).judge_relations(_query())


async def test_관계마다_같은_번호를_써도_후보_본문이_서로_덮이지_않습니다() -> None:
    """할 일은 질문을 풀고(ADDRESSES) 결정을 실행합니다(IMPLEMENTS). 두 관계가 모두 후보 1 을 씁니다."""
    kinds = {"q1": ProposalKind.QUESTION, "d1": ProposalKind.DECISION}
    questions = build_questions(ProposalKind.ACTION_ITEM, ["q1", "d1"], kinds, _POLICY)
    query = RelationQueryDto(
        Tsid(1),
        ProposalKind.ACTION_ITEM,
        "캐시 교체",
        "발화",
        (),
        questions,
        {"q1": "캐시를 언제 바꿉니까", "d1": "캐시를 바꿉니다"},
    )
    judge = _Scores({})

    await JevRelationJudge(judge, threshold=0.3).judge_relations(query)

    shown = judge.states[0]["후보 명제"]
    assert isinstance(shown, dict)
    assert sorted(map(str, shown.values())) == sorted(query.contents.values())


class _Partial(PropositionJudge):
    """물음 중 첫째 답만 돌려줍니다."""

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        return {questions[0].key: 1.0}


async def test_답이_빠진_후보는_관계_없음입니다() -> None:
    query = _query()

    answers = await JevRelationJudge(_Partial(), threshold=0.3).judge_relations(query)

    assert sum(len(numbers) for numbers in answers.values()) == 1
