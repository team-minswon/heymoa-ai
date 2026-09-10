import json
from typing import Annotated, Any

from pydantic import ConfigDict, Field

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, EvaluationAxis
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_relation import (
    MeetingRelationBody,
    RelationReferenceBody,
    ReviewReferenceBody,
)
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = [
    "MeetingRelationsBody",
    "MeetingEvaluationBody",
    "MeetingSummaryBody",
    "parse_archived_result",
]

type _Reference = RelationReferenceBody | ReviewReferenceBody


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


class _ClusterMemberBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: _Reference
    kind: ProposalKind
    uncertain: bool


class _RelationKeyBody(ServerBody):
    """같은 실행의 관계 결과 안에서 관계 하나를 가리키는 삼중항입니다."""

    model_config = ConfigDict(extra="forbid")
    source: _Reference
    target: _Reference
    kind: Annotated[str, Field(strict=True, pattern=r"^[A-Z][A-Z0-9_]*$")]


class _ClusterSignalsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposals: Annotated[int, Field(strict=True, ge=0)]
    conclusions: Annotated[int, Field(strict=True, ge=0)]
    open: Annotated[int, Field(strict=True, ge=0)]
    agenda_sequence: int | None


class _ClusterBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    ordinal: Annotated[int, Field(strict=True, gt=0)]
    agenda: _Reference | None
    center: _Reference | None
    members: list[_ClusterMemberBody]
    relations: list[_RelationKeyBody]
    also: list[_Reference]
    signals: _ClusterSignalsBody


class _ClusterSentenceBody(ServerBody):
    """헤드라인과 리드 문장입니다. 계약은 둘을 따로 이름 짓지만 모양이 같습니다."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    clusters: list[Annotated[int, Field(strict=True, gt=0)]] = Field(min_length=1)


class _DecisionSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: _Reference
    insights: list[_Reference]


class _ActionSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: _Reference
    progress: list[_Reference]


class _IssueSlotBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal: _Reference
    background: list[_Reference]
    resolved_by: list[_Reference]


class _ParagraphSlotsBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    decisions: list[_DecisionSlotBody]
    actions: list[_ActionSlotBody]
    issues: list[_IssueSlotBody]
    observations: list[_Reference]


class _SummarySentenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    proposals: list[_Reference] = Field(min_length=1)
    relations: list[_RelationKeyBody]


class _SummaryParagraphBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    ordinal: Annotated[int, Field(strict=True, gt=0)]
    topic: str = Field(min_length=1)
    slots: _ParagraphSlotsBody
    sentences: list[_SummarySentenceBody]
    open: list[_Reference]


class MeetingSummaryBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    clusters: list[_ClusterBody]
    headline: _ClusterSentenceBody | None
    lead: list[_ClusterSentenceBody]
    paragraphs: list[_SummaryParagraphBody]


def parse_archived_result(
    archived: ArchivedRegion,
) -> MeetingRelationsBody | MeetingEvaluationBody | MeetingSummaryBody:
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
        if archived.region is AnalysisRegion.SUMMARY:
            return _summary(value)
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


def _summary(value: dict[str, Any]) -> MeetingSummaryBody:
    # 요약 보관은 첫 버전부터 안쪽 형식이고 참조만 wire 모양으로 옮깁니다.
    converted = _with_wire_references(value)
    converted["clusters"] = converted.pop("clustering")["clusters"]
    return MeetingSummaryBody.model_validate(converted)


def _with_wire_references(value: Any) -> Any:
    """보관 본문 어디에 있든 안쪽 참조({id, revision[, category]})를 wire 참조로 바꿉니다."""
    if isinstance(value, dict):
        if {"id", "revision"} <= set(value) <= {"id", "revision", "category"}:
            return _reference(value)
        return {key: _with_wire_references(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_wire_references(item) for item in value]
    return value


def _evaluation(value: dict[str, Any]) -> MeetingEvaluationBody:
    observations = [
        dict(item, proposals=[_reference(ref) for ref in item["proposals"]])
        for item in value["observations"]
    ]
    return MeetingEvaluationBody.model_validate(dict(value, observations=observations))
