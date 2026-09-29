"""관계 사건 이력을 heymoa-server에 읽고 씁니다. 이름만 옮기고 판정은 하지 않습니다."""

from collections.abc import Sequence

import httpx
from pydantic import ValidationError

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationLedger,
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    RelationHistoryError,
)
from heymoa.infrastructure.server.live_mapping import to_wire_tsid
from heymoa.infrastructure.server.schemas.relations import (
    RelationEventBody,
    RelationEventsRequest,
    RelationEventsResponse,
)

__all__ = ["HttpRelationLedger"]

_STALE_HISTORY = "RELATION_EVENT_HISTORY_STALE"


class HttpRelationLedger(RelationLedger):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        path = _path(note_id)
        try:
            response = await self._client.get(path)
        except httpx.HTTPError as error:
            raise RelationLedgerError(f"{path}: {type(error).__name__}") from error
        return _read_history(response, path)

    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        path = _path(note_id)
        request = RelationEventsRequest(
            expected_relation_event_count=expected_length,
            events=tuple(_to_body(event) for event in events),
        )
        try:
            response = await self._client.post(
                path,
                content=request.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as error:
            raise RelationLedgerError(f"{path}: {type(error).__name__}") from error
        if response.status_code == 409 and _STALE_HISTORY in response.text:
            raise RelationLedgerConflictError(f"{path}: 읽은 뒤 이력이 늘었습니다")
        _read_history(response, path)


def _path(note_id: Tsid) -> str:
    return f"/internal/v1/notes/{to_wire_tsid(note_id)}/relation-events"


def _read_history(response: httpx.Response, path: str) -> tuple[RelationEvent, ...]:
    if response.status_code != 200:
        raise RelationLedgerError(f"{path}: server가 {response.status_code}로 답했습니다")
    try:
        body = RelationEventsResponse.model_validate_json(response.content)
        return tuple(_to_event(item) for item in body.data)
    except (ValidationError, ValueError, RelationHistoryError) as error:
        raise RelationLedgerError(f"{path}: 이력을 읽지 못했습니다") from error


def _to_event(body: RelationEventBody) -> RelationEvent:
    origin = None
    if body.origin_source_proposal_id and body.origin_target_proposal_id and body.origin_kind:
        origin = RelationEdge(
            body.origin_source_proposal_id, body.origin_target_proposal_id, body.origin_kind
        )
    return RelationEvent(
        RelationEventType(body.type),
        RelationEdge(body.source_proposal_id, body.target_proposal_id, body.kind),
        Actor(body.actor),
        body.source_revision,
        body.target_revision,
        body.reason,
        body.keep,
        origin,
    )


def _to_body(event: RelationEvent) -> RelationEventBody:
    origin = event.origin
    return RelationEventBody(
        type=event.type.value,
        actor=event.actor.value,
        kind=event.edge.kind,
        source_proposal_id=event.edge.source,
        source_revision=event.source_revision,
        target_proposal_id=event.edge.target,
        target_revision=event.target_revision,
        reason=event.reason,
        keep=event.keep,
        origin_source_proposal_id=None if origin is None else origin.source,
        origin_target_proposal_id=None if origin is None else origin.target,
        origin_kind=None if origin is None else origin.kind,
    )
