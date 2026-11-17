"""부분 그래프 조회의 종료 상태와 이어읽기 위치를 담습니다."""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, StrictBool, StrictStr, model_validator

from heymoa.application.identifiers.tsid import CanonicalTsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import KnowledgeReferenceBody
from heymoa.infrastructure.server.schemas.knowledge.queries import KnowledgeVersionBody


class _ContinuationBody(ServerBody):
    remaining_hops: Annotated[int, Field(strict=True, ge=1)]
    hop_offset: Annotated[int, Field(strict=True, ge=0)]


class _KnowledgeContinuationBody(_ContinuationBody):
    item_ids: Annotated[list[CanonicalTsid], Field(min_length=1)]
    after_relation_id: CanonicalTsid | None


class _ProposalContinuationBody(_ContinuationBody):
    proposal_ids: Annotated[list[CanonicalTsid], Field(min_length=1)]
    after_sequence: Annotated[int, Field(strict=True, ge=0)]


class _GraphBody(ServerBody):
    relations: list[dict[str, Any]]
    truncated: StrictBool
    stop_reason: Literal[
        "EXHAUSTED", "DEPTH", "LIMIT", "TARGET_FOUND", "NODE_LIMIT", "QUERY_LIMIT", "TIME_LIMIT"
    ]
    reached_depth: Annotated[int, Field(strict=True, ge=0)]
    relation_queries: Annotated[int, Field(strict=True, ge=0)]


class _KnowledgeItemBody(ServerBody):
    reference: KnowledgeReferenceBody
    content: StrictStr


class _ProposalItemBody(ServerBody):
    proposal_id: CanonicalTsid
    revision: Annotated[int, Field(strict=True, ge=0)]
    content: StrictStr


class KnowledgeGraphQueryBody(_GraphBody, KnowledgeVersionBody):
    items: list[_KnowledgeItemBody]
    matched_item_ids: list[CanonicalTsid]
    continuations: list[_KnowledgeContinuationBody]

    @model_validator(mode="after")
    def _partial_position(self) -> Self:
        if self.truncated != bool(self.continuations):
            raise ValueError("부분 조회 여부와 이어읽기 위치가 맞지 않습니다")
        return self


class ProposalGraphQueryBody(_GraphBody):
    proposals: list[_ProposalItemBody]
    matched_proposal_ids: list[CanonicalTsid]
    continuations: list[_ProposalContinuationBody]

    @model_validator(mode="after")
    def _partial_position(self) -> Self:
        if self.truncated != bool(self.continuations):
            raise ValueError("부분 조회 여부와 이어읽기 위치가 맞지 않습니다")
        return self
