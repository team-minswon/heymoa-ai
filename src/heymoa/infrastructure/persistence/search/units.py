from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.types import Text

from heymoa.application.dto.live.utterance import Utterance
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.domain.value_objects.unit_kind import UnitKind

__all__ = ["PgTranscriptUnits"]

_RECORD_BATCH = text(
    f"""
    INSERT INTO transcript_units
        (note_id, kind, from_sequence, to_sequence, text,
         run_key, start_ms, embedding_status, candidate_ids, segment_ids, metadata)
    SELECT CAST(:note_id AS text), '{UnitKind.BATCH.value}',
           :from_sequence, :to_sequence, :body, CAST(:run_key AS text), CAST(:start_ms AS bigint), 'PENDING',
           ARRAY(SELECT candidate_id FROM candidate_index
                 WHERE note_id = CAST(:note_id AS text)
                   AND created_sequence BETWEEN :from_sequence AND :to_sequence),
           :segment_ids,
           jsonb_build_object('start_ms', CAST(:start_ms AS bigint), 'run_key', CAST(:run_key AS text))
    WHERE NOT EXISTS (
        SELECT 1 FROM transcript_units
        WHERE note_id = CAST(:note_id AS text) AND kind = '{UnitKind.CHUNK.value}'
    )
    ON CONFLICT (note_id, from_sequence, to_sequence) WHERE kind = '{UnitKind.BATCH.value}'
    DO NOTHING
    RETURNING id
    """  # noqa: S608 — 삽입되는 것은 이 파일이 아는 enum 값뿐입니다
).bindparams(bindparam("segment_ids", type_=ARRAY(Text())))
"""`segment_ids` 와 `metadata` 는 되돌린 옛 앱이 읽는 칸입니다. 정본은 발화 행이고 새 앱은 안
읽지만, 앱만 되돌리는 배포에서 옛 앱의 검색 시각과 덮임 판정이 깨지지 않게 같이 씁니다
(`deploy/README.md` 되돌린 앱과의 호환). 다음 배포가 칸을 지울 때 같이 지웁니다."""

_NOTE_LOCK = text("SELECT pg_advisory_xact_lock(hashtext(:note_id))")

_RECORD_SEGMENTS = text(
    """
    INSERT INTO transcript_unit_segments
        (unit_id, ordinal, segment_id, sequence, text, start_ms)
    VALUES (:unit_id, :ordinal, :segment_id, :sequence, :text, :start_ms)
    """
)
_LOAD_LINES = text(
    f"""
    SELECT DISTINCT ON (segment.sequence)
           segment.segment_id, segment.sequence, segment.text, segment.start_ms
    FROM transcript_units AS unit
    JOIN transcript_unit_segments AS segment ON segment.unit_id = unit.id
    WHERE unit.note_id = CAST(:note_id AS text) AND unit.kind = '{UnitKind.BATCH.value}'
      AND unit.to_sequence >= :from_sequence AND unit.from_sequence <= :to_sequence
      AND segment.sequence BETWEEN :from_sequence AND :to_sequence
    ORDER BY segment.sequence
    """  # noqa: S608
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
            "from_sequence": unit.from_sequence,
            "to_sequence": unit.to_sequence,
            "body": unit.text,
            "run_key": unit.run_key,
            "start_ms": unit.start_ms,
            "segment_ids": [str(segment.segment_id) for segment in unit.segments],
        }
        async with self._session_factory() as session, session.begin():
            await session.execute(_NOTE_LOCK, {"note_id": params["note_id"]})
            unit_id = await session.scalar(_RECORD_BATCH, params)
            if unit_id is not None:
                await self._record_segments(session, unit_id, unit)
                return True
            return not await session.scalar(_CHUNK_EXISTS, {"note_id": params["note_id"]})

    async def load_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[Utterance, ...]:
        params = {
            "note_id": str(note_id),
            "from_sequence": from_sequence,
            "to_sequence": to_sequence,
        }
        async with self._session_factory() as session:
            rows = (await session.execute(_LOAD_LINES, params)).all()
        return tuple(
            Utterance(parse_tsid(segment_id), sequence, body, start_ms)
            for segment_id, sequence, body, start_ms in rows
        )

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
