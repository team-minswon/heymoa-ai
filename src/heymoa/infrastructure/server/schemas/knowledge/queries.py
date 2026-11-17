"""승인 지식 v2의 선택판과 이어읽기 경계입니다."""

from typing import Annotated, Any, Self

from pydantic import Field, StrictBool, model_validator

from heymoa.application.identifiers.tsid import CanonicalTsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import KnowledgePageBody
from heymoa.infrastructure.server.schemas.wire import INT64_MAX


class KnowledgeVersionBody(ServerBody):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]


class _QueryPageBody(KnowledgePageBody[dict[str, Any]]):
    @model_validator(mode="after")
    def _next_position(self) -> Self:
        if self.has_more and self.next_after_id is None:
            raise ValueError("남은 페이지의 위치가 없습니다")
        return self


class KnowledgeQueryItemsBody(KnowledgeVersionBody):
    items: list[dict[str, Any]]
    has_more: StrictBool
    next_item_id: CanonicalTsid | None

    @model_validator(mode="after")
    def _next_position(self) -> Self:
        if self.has_more and self.next_item_id is None:
            raise ValueError("남은 목록의 위치가 없습니다")
        return self


class KnowledgeQuerySourceBody(KnowledgeVersionBody):
    item: dict[str, Any]
    relations: _QueryPageBody
    evidence: _QueryPageBody
    origins: _QueryPageBody
