from typing import Any, cast

import pytest
from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationJudgeError
from heymoa.application.services.relations.candidates import build_questions
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.policies.loading import load_policies

_POLICY = load_policies().relations
_KINDS = {"a1": ProposalKind.ACTION_ITEM, "d1": ProposalKind.DECISION}


class _Model:
    def __init__(self, envelope: dict[str, Any]) -> None:
        self.envelope = envelope
        self.options: list[dict[str, object]] = []

    def with_structured_output(self, schema: object, **kwargs: object) -> "_Model":
        self.options.append(kwargs)
        return self

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        return self.envelope


def _query() -> RelationQueryDto:
    questions = build_questions(ProposalKind.ACTION_ITEM, ["d1"], _KINDS, _POLICY)
    return RelationQueryDto(
        Tsid(1),
        ProposalKind.ACTION_ITEM,
        "캐시 교체",
        "발화",
        (),
        questions,
        {"d1": "캐시를 바꿉니다"},
    )


async def _judge(envelope: dict[str, Any]) -> object:
    model = cast(BaseChatModel, _Model(envelope))
    return await LiveRelationJudge(model, "gpt/low", _POLICY).judge_relations(_query())


async def test_구조화_출력의_번호를_돌려줍니다() -> None:
    assert await _judge(
        {
            "parsed": {"addresses": [], "details": [], "implements": ["1"], "belongs_to": []},
            "parsing_error": None,
        }
    ) == {
        "ADDRESSES": [],
        "DETAILS": [],
        "IMPLEMENTS": [1],
        "BELONGS_TO": [],
    }


async def test_해석_오류를_판정_오류로_옮깁니다() -> None:
    with pytest.raises(RelationJudgeError):
        await _judge({"parsed": None, "parsing_error": ValueError("모양")})


async def test_캐시_키가_호출에_실립니다() -> None:
    model = _Model(
        {
            "parsed": {"addresses": [], "details": [], "implements": [], "belongs_to": []},
            "parsing_error": None,
        }
    )
    await LiveRelationJudge(cast(BaseChatModel, model), "gpt/low", _POLICY).judge_relations(
        _query()
    )
    assert str(model.options[0]["prompt_cache_key"]).startswith("live-relations-action_item:low:")
