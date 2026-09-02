from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.domain.value_objects.transcript_unit import UnitKind

__all__ = ["PgTranscriptUnits"]

_RECORD_BATCH = text(
    f"""
    INSERT INTO transcript_units
        (note_id, kind, segment_ids, from_sequence, to_sequence, text,
         run_key, start_ms, embedding_status, candidate_ids, metadata)
    SELECT CAST(:note_id AS text), '{UnitKind.BATCH.value}', CAST(:segment_ids AS text[]),
           :from_sequence, :to_sequence, :body, :run_key, :start_ms, 'PENDING',
           ARRAY(SELECT candidate_id FROM candidate_index
                 WHERE note_id = CAST(:note_id AS text)
                   AND created_sequence BETWEEN :from_sequence AND :to_sequence),
           '{{}}'::jsonb
    WHERE NOT EXISTS (
        SELECT 1 FROM transcript_units
        WHERE note_id = CAST(:note_id AS text) AND kind = '{UnitKind.CHUNK.value}'
    )
    ON CONFLICT (note_id, from_sequence, to_sequence) WHERE kind = '{UnitKind.BATCH.value}'
    DO NOTHING
    RETURNING id
    """  # noqa: S608 — 삽입되는 것은 이 파일이 아는 enum 값뿐입니다
)

_NOTE_LOCK = text("SELECT pg_advisory_xact_lock(hashtext(:note_id))")

_RECORD_SEGMENTS = text(
    """
    INSERT INTO transcript_unit_segments
        (unit_id, ordinal, segment_id, sequence, text, start_ms)
    VALUES (:unit_id, :ordinal, :segment_id, :sequence, :text, :start_ms)
    """
)
_CHUNK_EXISTS = text(
    "SELECT EXISTS (SELECT 1 FROM transcript_units "  # noqa: S608
    f"WHERE note_id = CAST(:note_id AS text) AND kind = '{UnitKind.CHUNK.value}')"
)


class PgTranscriptUnits(TranscriptUnits):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record_batch(self, unit: BatchUnit) -> bool:
        params = {
            "note_id": str(unit.note_id),
            "segment_ids": [str(segment.segment_id) for segment in unit.segments],
            "from_sequence": unit.from_sequence,
            "to_sequence": unit.to_sequence,
            "body": unit.text,
            "run_key": unit.run_key,
            "start_ms": unit.start_ms,
        }
        async with self._session_factory() as session, session.begin():
            await session.execute(_NOTE_LOCK, {"note_id": params["note_id"]})
            unit_id = await session.scalar(_RECORD_BATCH, params)
            if unit_id is not None:
                await self._record_segments(session, unit_id, unit)
                return True
            return not await session.scalar(_CHUNK_EXISTS, {"note_id": params["note_id"]})

    @staticmethod
    async def _record_segments(session: AsyncSession, unit_id: int, unit: BatchUnit) -> None:
        await session.execute(
            _RECORD_SEGMENTS,
            [
                {
                    "unit_id": unit_id,
                    "ordinal": ordinal,
                    "segment_id": str(segment.segment_id),
                    "sequence": segment.sequence,
                    "text": segment.text,
                    "start_ms": segment.started_at_ms,
                }
                for ordinal, segment in enumerate(unit.segments, start=1)
            ],
        )
