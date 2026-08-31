from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRow

__all__ = ["PgTranscriptUnits"]


class PgTranscriptUnits(TranscriptUnits):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record_batch(self, unit: BatchUnit) -> None:
        statement = (
            insert(TranscriptUnitRow)
            .values(
                note_id=str(unit.note_id),
                kind=UnitKind.BATCH.value,
                segment_ids=[str(segment_id) for segment_id in unit.segment_ids],
                from_sequence=unit.from_sequence,
                to_sequence=unit.to_sequence,
                text=unit.text,
                candidate_ids=[],
                attributes={"run_key": unit.run_key},
            )
            .on_conflict_do_nothing(
                index_elements=["note_id", "from_sequence", "to_sequence"],
                index_where=text(f"kind = '{UnitKind.BATCH.value}'"),
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
