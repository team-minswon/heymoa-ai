"""관계 질문의 구조화 출력 스키마와 응답 해석입니다."""

import json
from collections.abc import Sequence
from typing import Any

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.candidates import RelationQuestion

__all__ = ["RelationAnswerError", "build_relation_schema", "parse_relation_answers"]


class RelationAnswerError(ValueError):
    """모델 응답이 스키마 모양이 아닙니다."""


def build_relation_schema(
    name: str, questions: Sequence[RelationQuestion], policy: RelationPolicy
) -> dict[str, Any]:
    """질문 칸마다 후보 번호 배열을 받는 상수 스키마입니다. enum은 정책 상한으로만 정합니다."""
    numbers = [str(number) for number in range(1, policy.max_candidates_per_question + 1)]
    properties = {
        question.rule.field: {
            "type": "array",
            "items": {"type": "string", "enum": numbers},
            "maxItems": question.rule.max_targets,
        }
        for question in questions
    }
    return {
        "name": name,
        "strict": True,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


def parse_relation_answers(raw: str, questions: Sequence[RelationQuestion]) -> dict[str, list[int]]:
    """질문 칸 → 후보 번호입니다.

    Raises:
        RelationAnswerError: JSON이 아니거나 칸이 빠졌거나 번호가 정수로 읽히지 않을 때입니다.
    """
    try:
        body = json.loads(raw)
        return {
            question.rule.field: [int(number) for number in body[question.rule.field]]
            for question in questions
        }
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RelationAnswerError(f"관계 응답을 읽지 못했습니다: {type(error).__name__}") from error
