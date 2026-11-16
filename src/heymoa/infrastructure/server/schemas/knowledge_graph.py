"""APP-568 승인 관계 홉 확장 조회의 응답 `ProjectKnowledgeRelationsResponse` 입니다.

정본은 docs 미러 `contracts/specs/openapi3-server.yml` 이고 `@ 4e8e35f` 와 대조했습니다. 관계·항목은
기존 조회와 같은 뜻이되 근거가 빠집니다. 이어 읽기 커서는 없고 잘림 여부와 멈춘 홉만 옵니다.
여기 한 곳에만 둡니다.
"""

from typing import Annotated

from pydantic import Field, StrictBool

from heymoa.application.identifiers.tsid import CanonicalTsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    ApprovedItemBody,
    ApprovedRelationBody,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["GraphItemBody", "GraphRelationBody", "KnowledgeGraphBody"]


class GraphRelationBody(ApprovedRelationBody):
    """근거 없이 오고, 몇 번째 홉에서 발견됐는지가 붙습니다."""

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
