"""관계 사건 이력을 heymoa-ai DB 의 작업 원장에 읽고 씁니다. 이름만 옮기고 판정은 하지 않습니다.

메서드마다 트랜잭션을 열고 닫아, 판정(모델 호출) 동안 연결을 쥐지 않습니다(APP-766).
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationLedger,
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.application.interfaces.storage import StorageConflictError, StorageError
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdge,
    RelationEvent,
    RelationEventType,
)
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.live.rows import RelationEventRecord

__all__ = ["PgRelationLedger"]


@component
class PgRelationLedger(PgRepository, RelationLedger, purpose=Purpose.RELATIONS):
    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        try:
            return await self._read_events(note_id)
        except (StorageError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise RelationLedgerError(f"{note_id}: 이력을 읽지 못했습니다") from error

    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        try:
            await self._write_events(note_id, expected_length, events)
        except StorageConflictError as error:
            raise RelationLedgerConflictError(
                f"{note_id}: 같은 자리에 먼저 쓴 이력이 있습니다"
            ) from error
        except StorageError as error:
            raise RelationLedgerError(f"{note_id}: 이력을 쓰지 못했습니다") from error

    @transactional(READ_ONLY)
    def _read_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        statement = (
            select(RelationEventRecord)
            .where(RelationEventRecord.note_id == note_id)
            .order_by(RelationEventRecord.seq)
        )
        return tuple(_to_event(row) for row in current_session().scalars(statement))

    @transactional()
    def _write_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        """길이를 센 뒤 그 다음 자리부터 씁니다. 동시에 같은 자리를 쓰면 기본 키가 늦은 쪽을 막습니다."""
        session = current_session()
        length = session.scalar(select(func.count()).where(RelationEventRecord.note_id == note_id))
        if length != expected_length:
            raise RelationLedgerConflictError(
                f"{note_id}: 읽은 뒤 이력이 늘었습니다({expected_length} → {length})"
            )
        session.add_all(
            _to_record(note_id, expected_length + offset, event)
            for offset, event in enumerate(events)
        )


def _to_event(row: RelationEventRecord) -> RelationEvent:
    payload = row.payload
    origin = None
    if payload.get("origin_kind"):
        origin = RelationEdge(
            payload["origin_source_proposal_id"],
            payload["origin_target_proposal_id"],
            payload["origin_kind"],
        )
    return RelationEvent(
        RelationEventType(row.type),
        RelationEdge(row.source_proposal_id, row.target_proposal_id, row.kind),
        Actor(row.actor),
        payload["source_revision"],
        payload["target_revision"],
        payload["reason"],
        payload["keep"],
        origin,
    )


def _to_record(note_id: Tsid, seq: int, event: RelationEvent) -> RelationEventRecord:
    origin = event.origin
    payload: dict[str, Any] = {
        "source_revision": event.source_revision,
        "target_revision": event.target_revision,
        "reason": event.reason,
        "keep": event.keep,
        "origin_source_proposal_id": None if origin is None else origin.source,
        "origin_target_proposal_id": None if origin is None else origin.target,
        "origin_kind": None if origin is None else origin.kind,
    }
    return RelationEventRecord(
        note_id=note_id,
        seq=seq,
        type=event.type.value,
        source_proposal_id=event.edge.source,
        target_proposal_id=event.edge.target,
        kind=event.edge.kind,
        actor=event.actor.value,
        payload=payload,
    )
