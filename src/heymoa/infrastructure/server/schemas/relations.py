"""heymoa-server 관계 원장의 wire 모양입니다(APP-921 §9)."""

from typing import Literal

from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = [
    "RelationAppendBody",
    "RelationEndpointBody",
    "RelationEventBody",
    "RelationEventsRequest",
    "RelationHistoryBody",
    "RelationOriginBody",
    "RelationStoredEventBody",
]


class RelationEndpointBody(ServerBody):
    proposal_id: str
    revision: int


class RelationOriginBody(ServerBody):
    source: RelationEndpointBody
    target: RelationEndpointBody
    kind: str


class RelationEventBody(ServerBody):
    type: str
    actor: str
    source: RelationEndpointBody
    target: RelationEndpointBody
    kind: str
    definition_version: int
    label: str
    reason: str | None = None
    """우리가 남긴 근거 발화 식별자·사유입니다. 서버는 그대로 담아 돌려줍니다."""
    origin: RelationOriginBody | None = None


class RelationStoredEventBody(RelationEventBody):
    sequence: int


class RelationHistoryBody(ServerBody):
    events: tuple[RelationStoredEventBody, ...]
    next_since: int | None = None
    """다음 쪽을 받을 `since` 입니다. 비면 마지막 쪽입니다."""


class RelationEventsRequest(ServerBody):
    cycle_key: str
    """판정 바퀴의 식별자입니다. 서버는 같은 노트·같은 값의 두 번째 요청에 첫 응답을 돌려줍니다."""
    events: tuple[RelationEventBody, ...]


class _RelationAppendResultBody(ServerBody):
    status: Literal["APPLIED", "REJECTED"]
    sequence: int | None = None
    reason: str | None = None


class RelationAppendBody(ServerBody):
    results: tuple[_RelationAppendResultBody, ...]
    """보낸 사건과 같은 순서로 하나씩입니다."""
