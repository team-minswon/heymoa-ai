import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.domain.value_objects.transcript_unit import UnitKind

__all__ = ["PgTranscriptUnits"]

_RECORD_BATCH = text(
    f"""
    INSERT INTO transcript_units
        (note_id, kind, segment_ids, from_sequence, to_sequence, text, candidate_ids, metadata)
    SELECT CAST(:note_id AS text), '{UnitKind.BATCH.value}', CAST(:segment_ids AS text[]),
           :from_sequence, :to_sequence, :body,
           ARRAY(SELECT candidate_id FROM candidate_index
                 WHERE note_id = CAST(:note_id AS text)
                   AND created_sequence BETWEEN :from_sequence AND :to_sequence),
           CAST(:attributes AS jsonb)
    WHERE NOT EXISTS (
        SELECT 1 FROM transcript_units
        WHERE note_id = CAST(:note_id AS text) AND kind = '{UnitKind.CHUNK.value}'
    )
    ON CONFLICT (note_id, from_sequence, to_sequence) WHERE kind = '{UnitKind.BATCH.value}'
    DO NOTHING
    RETURNING id
    """  # noqa: S608 — 삽입되는 것은 이 파일이 아는 enum 값뿐입니다
)
"""배치 하나를 넣습니다. **두 가지를 한 질의로 정합니다.**

`ARRAY(...)` 는 이 구간에서 태어난, 이미 색인된 후보를 잇습니다 — 피드가 이 배치보다
먼저 돌면 이을 행이 아직 없어 그쪽 링크가 0행을 갱신하고 커서만 앞섭니다. 반대 순서는
피드의 `_LINK_BATCH` 가 잇습니다.

`NOT EXISTS` 는 분석 커터가 이미 정본을 세운 노트를 비켜갑니다. 늦게 도착한 apply 가
배치를 넣으면 그 노트의 전사가 두 벌 검색됩니다. **아래 잠금과 짝으로 막습니다** —
잠금이 커터의 미커밋 창을 세우고, 이 조건이 이미 커밋된 정본을 비켜갑니다.
"""

_NOTE_LOCK = text("SELECT pg_advisory_xact_lock(hashtext(:note_id))")
"""회의 하나의 단위 표를 고치는 자리를 한 줄로 세웁니다 (`PgTranscriptIndex.reindex` 와 같은 키)."""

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
            "segment_ids": [str(segment_id) for segment_id in unit.segment_ids],
            "from_sequence": unit.from_sequence,
            "to_sequence": unit.to_sequence,
            "body": unit.text,
            "attributes": json.dumps({"run_key": unit.run_key, "start_ms": unit.start_ms}),
        }
        async with self._session_factory() as session, session.begin():
            # **`reindex` 와 같은 잠금입니다.** 가시성 검사만으로는 커터가 옛 행을 지우고
            # 새 조각을 넣는 미커밋 창을 못 막습니다 — 그 사이에 들어온 배치는 CHUNK 를
            # 못 보고 통과합니다. 커터는 회의당 한 번이고 이 삽입은 ~ms 라 경합 비용이
            # 사실상 없습니다.
            await session.execute(_NOTE_LOCK, {"note_id": params["note_id"]})
            if await session.scalar(_RECORD_BATCH, params) is not None:
                return True
            # 0행이 둘 중 무엇인지 여기서만 가릅니다. 같은 구간의 재전송은 이미 남은
            # 것이라 남긴 것으로 세고, CHUNK 에 밀린 것만 안 남긴 것입니다.
            return not await session.scalar(_CHUNK_EXISTS, {"note_id": params["note_id"]})
