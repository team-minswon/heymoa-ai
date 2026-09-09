"""APP-568 승인 관계 홉 확장 조회의 응답입니다 (docs `spec/APP-568/spec.md @ d035cd5`).

관계·항목은 기존 조회와 같은 뜻이되 근거가 빠집니다. 이어 읽기 커서는 없고 잘림 여부와 멈춘
홉만 옵니다. 키 이름(`relations`·`items`·`truncated`·`truncatedAtHop`·관계의 `hop`)은 서버 세션이 확인한
것이고 생성 계약(openapi3)이 나오면 그것이 정본입니다. 여기 한 곳에만 둡니다.
"""

from typing import Annotated

from pydantic import Field, StrictBool

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    ApprovedItemBody,
    ApprovedRelationBody,
    KnowledgeTsid,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["GraphItemBody", "GraphRelationBody", "KnowledgeGraphBody"]


class GraphRelationBody(ApprovedRelationBody):
    """근거 없이 오고, 몇 번째 홉에서 발견됐는지가 붙습니다."""

    evidence: list[KnowledgeTsid] = Field(default_factory=list)
    hop: Annotated[int, Field(strict=True, ge=1)]


class GraphItemBody(ApprovedItemBody):
    evidence: list[KnowledgeTsid] = Field(default_factory=list)


class KnowledgeGraphBody(ServerBody):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    relations: list[GraphRelationBody]
    items: list[GraphItemBody]
    truncated: StrictBool
    truncated_at_hop: Annotated[int, Field(strict=True, ge=1)] | None
    """잘리지 않았으면 null 입니다."""
