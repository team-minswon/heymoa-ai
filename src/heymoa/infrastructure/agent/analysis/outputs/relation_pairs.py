"""엄격한 관계 조건과 약한 이어짐 근거를 묻는 쌍 판정 출력입니다."""

from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StrictStr, create_model, model_validator

from heymoa.application.dto.meeting_analysis.meeting_links import LinkAnswerDraftDto
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition

__all__ = ["relation_pair_output"]

_Answer = Literal["예", "아니오", "모름"]


class _PairAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    h: StrictStr
    same_target: _Answer
    team_decided: _Answer
    incompatible: _Answer
    replaces: _Answer
    cancels: _Answer
    closed: _Answer
    continues: _Answer
    reason: StrictStr


class _PairOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[_PairAnswer]

    def to_drafts(self) -> tuple[LinkAnswerDraftDto, ...]:
        return tuple(
            LinkAnswerDraftDto(
                int(answer.h[1:]) - 1,
                {
                    LinkCondition(key): LinkAnswer(value)
                    for key, value in answer.model_dump(exclude={"h", "reason"}).items()
                },
                answer.reason,
            )
            for answer in self.answers
        )


def relation_pair_output(count: int) -> type[_PairOutput]:
    if count < 1:
        raise ValueError("관계 판정에는 쌍이 하나 이상 필요합니다")
    names = tuple(f"H{index}" for index in range(1, count + 1))
    labels: Any = Literal.__getitem__(names)
    answer = create_model("RelationPairAnswer", __base__=_PairAnswer, h=(labels, ...))

    def require_answers(output: _PairOutput) -> _PairOutput:
        if {answer.h for answer in output.answers} != set(names):
            raise ValueError("관계 판정은 모든 쌍에 답해야 합니다")
        return output

    return create_model(
        "RelationPairOutput",
        __base__=_PairOutput,
        __validators__={
            "require_answers": cast(Any, model_validator(mode="after")(require_answers))
        },
        answers=(list[answer], Field(min_length=count)),
    )
