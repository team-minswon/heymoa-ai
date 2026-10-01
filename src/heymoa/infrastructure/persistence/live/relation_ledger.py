"""관계 사건 이력을 heymoa-ai DB 의 작업 원장에 읽고 씁니다. 이름만 옮기고 판정은 하지 않습니다.

메서드마다 세션을 열고 닫아, 판정(모델 호출) 동안 연결을 쥐지 않습니다(APP-766).
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
)
from heymoa.infrastructure.persistence.live.rows import RelationEventRecord

__all__ = ["PgRelationLedger"]

_NOTE_LOCK = text("SELECT pg_advisory_xact_lock(hashtext(:note_id))")


class PgRelationLedger(RelationLedger):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        statement = (
            select(RelationEventRecord)
            .where(RelationEventRecord.note_id == str(note_id))
            .order_by(RelationEventRecord.seq)
        )
        try:
            async with self._session_factory() as session:
                rows = (await session.scalars(statement)).all()
            return tuple(_to_event(row) for row in rows)
        except (SQLAlchemyError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise RelationLedgerError(f"{note_id}: 이력을 읽지 못했습니다") from error

    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        note = str(note_id)
        try:
            async with self._session_factory() as session, session.begin():
                # 같은 회의의 덧붙이기를 한 줄로 세워, 길이를 세고 쓰는 사이에 끼어들지 못하게 합니다.
                await session.execute(_NOTE_LOCK, {"note_id": note})
                length = await session.scalar(
                    select(func.count()).where(RelationEventRecord.note_id == note)
                )
                if length != expected_length:
                    raise RelationLedgerConflictError(
                        f"{note_id}: 읽은 뒤 이력이 늘었습니다({expected_length} → {length})"
                    )
                session.add_all(
                    _to_record(note, expected_length + offset, event)
                    for offset, event in enumerate(events)
                )
        except SQLAlchemyError as error:
            raise RelationLedgerError(f"{note_id}: 이력을 쓰지 못했습니다") from error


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


def _to_record(note_id: str, seq: int, event: RelationEvent) -> RelationEventRecord:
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
