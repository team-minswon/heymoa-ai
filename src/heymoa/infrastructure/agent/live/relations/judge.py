"""관계 질문을 구조화 출력 호출 한 번으로 묻습니다."""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.interfaces.relations import RelationJudge, RelationJudgeError
from heymoa.application.policies.relations import RelationPolicy
from heymoa.infrastructure.agent.live.model_io.invoke import cache_key, invoke_json
from heymoa.infrastructure.agent.live.relations.prompt import (
    RelationPromptInput,
    render_relation_input,
    render_relation_instructions,
)
from heymoa.infrastructure.agent.live.relations.schema import (
    build_relation_schema,
    parse_relation_answers,
)
from heymoa.infrastructure.llm.prompts import ResolvedPrompt

__all__ = ["LiveRelationJudge"]


class LiveRelationJudge(RelationJudge):
    """지시는 코드의 질문 문장으로 렌더하고 프롬프트 저장소(`prompts.yml`)를 거치지 않습니다.

    질문 문장의 정본이 정책 파일이라, 프롬프트 저장소에 두 벌을 두지 않으려는 것입니다.
    """

    def __init__(self, model: BaseChatModel, model_version: str, policy: RelationPolicy) -> None:
        self._model = model
        self._model_version = model_version
        self._policy = policy

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        prompt = ResolvedPrompt("", render_relation_instructions(query.kind, query.questions))
        source = RelationPromptInput(query.kind, query.content, query.utterance, query.context)
        response = await invoke_json(
            self._model,
            prompt=prompt,
            rendered=render_relation_input(source, query.questions, query.contents),
            schema=build_relation_schema(
                f"relations_{query.kind.lower()}", query.questions, self._policy
            ),
            key=cache_key(
                f"relations-{query.kind.lower()}",
                self._model_version,
                prompt.version,
                query.note_id,
            ),
            config={"run_name": "judge-live-relations", "tags": ["live-relations"]},
        )
        return parse_relation_answers(_parsed(response), query.questions)


def _parsed(response: Any) -> object:
    if not isinstance(response, dict):
        raise RelationJudgeError(f"구조화 출력 봉투가 아닙니다: {type(response).__name__}")
    if isinstance(error := response.get("parsing_error"), Exception):
        raise RelationJudgeError("구조화 출력을 읽지 못했습니다") from error
    return response.get("parsed")
