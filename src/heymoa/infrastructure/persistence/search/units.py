from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import TextClause

from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRow

__all__ = ["PgTranscriptUnits"]

_BORN_HERE = (
    "ARRAY(SELECT candidate_id FROM candidate_index WHERE note_id = :link_note"
    " AND created_sequence BETWEEN :link_from AND :link_to)"
)
"""이 구간에서 태어난, 이미 색인된 후보들입니다.

**연결은 양쪽에서 겁니다.** 피드가 이 배치보다 먼저 돌면 이을 행이 아직 없어 링크가
0행을 갱신하고 커서만 앞서서, 삽입 쪽이 안 이으면 그 후보가 되살리기 축에 영영 안
걸립니다. 반대 순서는 피드의 `_LINK_BATCH` 가 잇습니다.
"""


def _born_here(unit: BatchUnit) -> TextClause:
    return text(_BORN_HERE).bindparams(
        link_note=str(unit.note_id),
        link_from=unit.from_sequence,
        link_to=unit.to_sequence,
    )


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
                candidate_ids=_born_here(unit),
                attributes={"run_key": unit.run_key},
            )
            .on_conflict_do_nothing(
                index_elements=["note_id", "from_sequence", "to_sequence"],
                index_where=text(f"kind = '{UnitKind.BATCH.value}'"),
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
