import pytest

from heymoa.application.interfaces.relations import RelationJudgeError
from heymoa.application.services.relations.candidates import build_questions
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.relations.prompt import render_relation_instructions
from heymoa.infrastructure.agent.live.relations.schema import (
    build_relation_schema,
    parse_relation_answers,
)
from heymoa.infrastructure.policies.loading import load_policies

_POLICY = load_policies().relations
_KINDS = {"d1": ProposalKind.DECISION, "d2": ProposalKind.DECISION, "i1": ProposalKind.ISSUE}


def _questions(candidates: list[str]):  # type: ignore[no-untyped-def]
    return build_questions(ProposalKind.ACTION_ITEM, candidates, _KINDS, _POLICY)


def test_후보_수가_달라도_출발_종류가_같으면_스키마가_같습니다() -> None:
    assert build_relation_schema("x", _questions(["d1"]), _POLICY) == build_relation_schema(
        "x", _questions(["d1", "d2", "i1"]), _POLICY
    )


def test_후보_수가_달라도_출발_종류가_같으면_지시문이_같습니다() -> None:
    few, many = _questions(["d1"]), _questions(["d1", "d2", "i1"])
    assert render_relation_instructions(
        ProposalKind.ACTION_ITEM, few
    ) == render_relation_instructions(ProposalKind.ACTION_ITEM, many)


def test_칸이_빠진_응답은_읽지_않습니다() -> None:
    with pytest.raises(RelationJudgeError):
        parse_relation_answers({"implements": ["1"]}, _questions(["d1", "i1"]))


def test_응답의_번호를_정수로_읽습니다() -> None:
    assert parse_relation_answers(
        {"addresses": [], "details": [], "implements": ["1"], "belongs_to": []},
        _questions(["d1", "i1"]),
    ) == {
        "ADDRESSES": [],
        "DETAILS": [],
        "IMPLEMENTS": [1],
        "BELONGS_TO": [],
    }


@pytest.mark.parametrize("value", [[1], [True], ["1.9"], "1"])
def test_스키마의_숫자_문자열이_아닌_번호는_읽지_않습니다(value: object) -> None:
    with pytest.raises(RelationJudgeError):
        parse_relation_answers(
            {"addresses": [], "belongs_to": [], "implements": value}, _questions(["d1", "i1"])
        )
