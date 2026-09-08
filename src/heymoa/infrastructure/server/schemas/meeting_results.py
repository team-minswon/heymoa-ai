import json
from typing import Any

from pydantic import ConfigDict, Field

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, EvaluationAxis
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_relation import (
    MeetingRelationBody,
    RelationReferenceBody,
    ReviewReferenceBody,
)
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["MeetingRelationsBody", "MeetingEvaluationBody", "parse_archived_result"]


class _ContextAdditionBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: RelationReferenceBody | ReviewReferenceBody
    explanation: str = Field(min_length=1)
    citations: list[TsidWire]
    judgment: RelationJudgment


class MeetingRelationsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    contexts: list[_ContextAdditionBody]
    relations: list[MeetingRelationBody]


class _EvaluationObservationBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    axis: EvaluationAxis
    observation: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)
    proposals: list[RelationReferenceBody | ReviewReferenceBody]
    citations: list[TsidWire]


class MeetingEvaluationBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    observations: list[_EvaluationObservationBody]
    scope: str = Field(min_length=1)
    criteria: str = Field(min_length=1)
    unavailable_reason: str | None


def parse_archived_result(archived: ArchivedRegion) -> MeetingRelationsBody | MeetingEvaluationBody:
    """보관 형식만 옮깁니다. 현재 관계 enum이나 모델로 과거 결과를 다시 판정하지 않습니다."""
    if archived.body is None:
        raise ValueError("성공 결과의 보관 본문이 없습니다")
    value = json.loads(archived.body)
    if not isinstance(value, dict):
        raise ValueError("보관 본문이 객체가 아닙니다")
    has_version = "format_version" in value
    version = value.pop("format_version", None)
    if has_version and (type(version) is not int or version != 1):
        raise ValueError("지원하지 않는 보관 형식입니다")
    try:
        if archived.region is AnalysisRegion.RELATIONS:
            return _relations(value, version)
        return _evaluation(value)
    except (KeyError, TypeError) as error:
        raise ValueError("보관 결과의 필드 형식이 올바르지 않습니다") from error


def _reference(value: dict[str, Any]) -> dict[str, Any]:
    if "category" in value:
        if value["category"] != "REVIEW":
            raise ValueError("지원하지 않는 보관 참조 종류입니다")
        return {"type": "REVIEW", "itemId": value["id"], "revision": value["revision"]}
    return {"proposalId": value["id"], "revision": value["revision"]}


def _relations(value: dict[str, Any], version: int | None) -> MeetingRelationsBody:
    # 버전 없는 초기 보관분은 관계만 camelCase였고 맥락·평가는 안쪽 형식이었습니다.
    contexts = [dict(item, proposal=_reference(item["proposal"])) for item in value["contexts"]]
    relations = value["relations"]
    if version == 1:
        relations = [
            dict(item, source=_reference(item["source"]), target=_reference(item["target"]))
            for item in relations
        ]
    return MeetingRelationsBody.model_validate(dict(value, contexts=contexts, relations=relations))


def _evaluation(value: dict[str, Any]) -> MeetingEvaluationBody:
    observations = [
        dict(item, proposals=[_reference(ref) for ref in item["proposals"]])
        for item in value["observations"]
    ]
    return MeetingEvaluationBody.model_validate(dict(value, observations=observations))
