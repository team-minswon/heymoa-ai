"""heymoa-server 관계 사건 이력의 wire 모양입니다(PRO-48 테스트 계약)."""

from typing import Literal

from pydantic import BaseModel

from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = ["RelationEventBody", "RelationEventsResponse", "RelationEventsRequest"]


class RelationEventBody(ServerBody):
    type: str
    actor: str
    kind: str
    source_proposal_id: str
    source_revision: int
    target_proposal_id: str
    target_revision: int
    reason: str = ""
    keep: bool = True
    origin_source_proposal_id: str | None = None
    origin_target_proposal_id: str | None = None
    origin_kind: str | None = None


class RelationEventsRequest(ServerBody):
    expected_relation_event_count: int
    events: tuple[RelationEventBody, ...]


class RelationEventsResponse(BaseModel):
    """이력은 배열로 옵니다. 봉투의 `data`가 객체가 아니라 목록이라 `SuccessResponse`를 못 씁니다."""

    success: Literal[True]
    data: tuple[RelationEventBody, ...]
    error: None = None
