"""승인 관계 홉 확장 조회의 응답 `ProjectKnowledgeRelationsResponse` 를 담습니다."""

from typing import Annotated

from pydantic import Field, StrictBool

from heymoa.application.identifiers.tsid import CanonicalTsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import (
    ApprovedItemBody,
    ApprovedRelationBody,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["GraphItemBody", "GraphRelationBody", "KnowledgeGraphBody"]


class GraphRelationBody(ApprovedRelationBody):
    """근거 없이 오는 승인 관계입니다. 몇 번째 홉에서 찾았는지가 붙습니다."""

    evidence: list[CanonicalTsid] = Field(default_factory=list)
    hop: Annotated[int, Field(strict=True, ge=1)]


class GraphItemBody(ApprovedItemBody):
    evidence: list[CanonicalTsid] = Field(default_factory=list)


class KnowledgeGraphBody(ServerBody):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    relations: list[GraphRelationBody]
    items: list[GraphItemBody]
    truncated: StrictBool
    truncated_at_hop: Annotated[int, Field(strict=True, ge=1)] | None
    """잘리지 않았으면 null 입니다."""
