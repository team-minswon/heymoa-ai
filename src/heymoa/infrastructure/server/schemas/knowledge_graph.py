"""APP-563 일괄 확장 조회의 응답입니다.

**계약 문서 전의 가정입니다.** 상세 조회의 관계 페이지 봉투에 양 끝점 항목을 더한 모양으로
두었고, APP-563 checkpoint 와 대조한 뒤 이름을 맞춥니다.
"""

from typing import Annotated

from pydantic import Field

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    ApprovedItemBody,
    ApprovedRelationBody,
    KnowledgePageBody,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["KnowledgeGraphBody"]


class KnowledgeGraphBody(ServerBody):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    relations: KnowledgePageBody[ApprovedRelationBody]
    endpoints: list[ApprovedItemBody]
