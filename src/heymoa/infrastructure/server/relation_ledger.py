"""관계 사건 이력을 heymoa-server에 읽고 씁니다. 이름만 옮기고 판정은 하지 않습니다.

읽은 이력은 회의별로 기억합니다. 서버에는 이어 받는 자리가 없어 cycle 마다 전체를 받으면 회의
전체로 제곱에 비례하고, 덧붙이기 응답이 이어 붙인 뒤의 이력 전체라 그것으로 기억을 갱신합니다.
기억이 낡아도(사람이나 다른 인스턴스가 덧붙임) 덧붙이기가 읽은 길이로 막히므로 틀린 사건은 안
들어가고, 그때 기억을 버려 다음에 전체를 다시 받습니다.
"""

from collections import OrderedDict
from collections.abc import Sequence

import httpx
from pydantic import ValidationError

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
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

_REMEMBERED_NOTES = 256
"""이력을 기억해 두는 회의 수입니다. 태스크 하나가 동시에 도는 회의보다 넉넉히 둡니다."""


class HttpRelationLedger(RelationEventRepository):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._histories: OrderedDict[Tsid, tuple[RelationEventVo, ...]] = OrderedDict()

    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        remembered = self._histories.get(note_id)
        if remembered is not None:
            self._histories.move_to_end(note_id)
            return remembered
        path = _path(note_id)
        try:
            response = await self._client.get(path)
        except httpx.HTTPError as error:
            raise RelationLedgerError(f"{path}: {type(error).__name__}") from error
        return self._remember(note_id, _read_history(response, path))

    async def save_all(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEventVo]
    ) -> None:
        path = _path(note_id)
        # 들어갔는지 모르는 실패도 있어, 성공한 응답으로 다시 채우기 전까지 기억을 믿지 않습니다.
        self._histories.pop(note_id, None)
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
        self._remember(note_id, _read_history(response, path))

    def _remember(
        self, note_id: Tsid, history: tuple[RelationEventVo, ...]
    ) -> tuple[RelationEventVo, ...]:
        self._histories[note_id] = history
        self._histories.move_to_end(note_id)
        if len(self._histories) > _REMEMBERED_NOTES:
            self._histories.popitem(last=False)
        return history


def _path(note_id: Tsid) -> str:
    return f"/internal/v1/notes/{to_wire_tsid(note_id)}/relation-events"


def _read_history(response: httpx.Response, path: str) -> tuple[RelationEventVo, ...]:
    if response.status_code != 200:
        raise RelationLedgerError(f"{path}: server가 {response.status_code}로 답했습니다")
    try:
        body = RelationEventsResponse.model_validate_json(response.content)
        return tuple(_to_event(item) for item in body.data)
    except (ValidationError, ValueError, RelationHistoryError) as error:
        raise RelationLedgerError(f"{path}: 이력을 읽지 못했습니다") from error


def _to_event(body: RelationEventBody) -> RelationEventVo:
    origin = None
    if body.origin_source_proposal_id and body.origin_target_proposal_id and body.origin_kind:
        origin = RelationEdgeVo(
            body.origin_source_proposal_id, body.origin_target_proposal_id, body.origin_kind
        )
    return RelationEventVo(
        RelationEventType(body.type),
        RelationEdgeVo(body.source_proposal_id, body.target_proposal_id, body.kind),
        Actor(body.actor),
        body.source_revision,
        body.target_revision,
        body.reason,
        body.keep,
        origin,
    )


def _to_body(event: RelationEventVo) -> RelationEventBody:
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
