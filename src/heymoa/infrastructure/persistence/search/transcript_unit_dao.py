from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.transcript_units import BatchUnitDto, TranscriptUnitRepository
from heymoa.domain.value_objects.unit_kind import UnitKind
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.deleted_note_record import DeletedNoteRecord
from heymoa.infrastructure.persistence.search.embeddings import EmbeddingStatus
from heymoa.infrastructure.persistence.search.note_lock import lock_note
from heymoa.infrastructure.persistence.search.records import (
    ProposalIndexRecord,
    TranscriptUnitRecord,
    TranscriptUnitSegmentRecord,
)

__all__ = ["TranscriptUnitDao"]

_UNIT = TranscriptUnitRecord
_SEGMENT = TranscriptUnitSegmentRecord


@component
class TranscriptUnitDao(BaseDao, TranscriptUnitRepository):
    @transactional()
    def save_batch(self, unit: BatchUnitDto) -> bool:
        """배치 하나를 남깁니다. 커터가 이미 전사를 덮었으면(CHUNK) 남기지 않고 거짓입니다.

        재적재(`PgTranscriptIndex.reindex`)와 같은 회의 잠금을 잡아 둘이 엇갈리지 않습니다.
        """
        session = current_session()
        note_id = str(unit.note_id)
        lock_note(note_id)
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id == note_id))):
            return False
        chunked = exists().where(_UNIT.note_id == note_id, _UNIT.kind == UnitKind.CHUNK.value)
        if session.scalar(select(chunked)):
            return False
        proposal = ProposalIndexRecord
        born_here = select(proposal.candidate_id).where(
            proposal.note_id == note_id,
            proposal.created_sequence.between(unit.from_sequence, unit.to_sequence),
        )
        statement = (
            insert(_UNIT)
            .values(
                note_id=note_id,
                kind=UnitKind.BATCH.value,
                from_sequence=unit.from_sequence,
                to_sequence=unit.to_sequence,
                text=unit.text,
                run_key=unit.run_key,
                start_ms=unit.start_ms,
                embedding_status=EmbeddingStatus.PENDING,
                candidate_ids=list(session.scalars(born_here)),
                # 되돌린 옛 앱이 읽는 칸입니다. 정본은 발화 행입니다(`deploy/README.md` 되돌린 앱과의 호환).
                segment_ids=[str(segment.segment_id) for segment in unit.segments],
                attributes={"start_ms": unit.start_ms, "run_key": unit.run_key},
            )
            .on_conflict_do_nothing(
                index_elements=[_UNIT.note_id, _UNIT.from_sequence, _UNIT.to_sequence],
                index_where=fixed(_UNIT.kind, UnitKind.BATCH),
            )
            .returning(_UNIT.id)
        )
        unit_id = session.scalar(statement)
        if unit_id is not None:
            session.add_all(
                _SEGMENT(
                    unit_id=unit_id,
                    ordinal=ordinal,
                    segment_id=str(segment.segment_id),
                    sequence=segment.sequence,
                    text=segment.text,
                    start_ms=segment.started_at_ms,
                )
                for ordinal, segment in enumerate(unit.segments, start=1)
            )
        return True

    @transactional(READ_ONLY)
    def find_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[UtteranceDto, ...]:
        statement = (
            select(_SEGMENT.segment_id, _SEGMENT.sequence, _SEGMENT.text, _SEGMENT.start_ms)
            .join(_UNIT, _SEGMENT.unit_id == _UNIT.id)
            .where(
                _UNIT.note_id == str(note_id),
                fixed(_UNIT.kind, UnitKind.BATCH),
                _UNIT.to_sequence >= from_sequence,
                _UNIT.from_sequence <= to_sequence,
                _SEGMENT.sequence.between(from_sequence, to_sequence),
            )
            .distinct(_SEGMENT.sequence)
            .order_by(_SEGMENT.sequence)
        )
        return tuple(
            UtteranceDto(parse_tsid(segment_id), sequence, body, start_ms)
            for segment_id, sequence, body, start_ms in current_session().execute(statement)
        )
