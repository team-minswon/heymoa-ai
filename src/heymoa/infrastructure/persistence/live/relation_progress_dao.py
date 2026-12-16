"""회의 중 관계 thread 의 진행을 저장합니다. 본 명제 목록은 실시간 진행 표에, 끝점 변화는 연결 진행 표에 둡니다."""

from collections.abc import Sequence

from sqlalchemy import bindparam, cast, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH, insert

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.application.services.relations.endpoints import SAVED_RECORD
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.live.live_progress_statements import OPEN
from heymoa.infrastructure.persistence.live.records import LiveAttemptRecord, LiveProgressRecord
from heymoa.infrastructure.persistence.search.embeddings import EmbeddingStatus
from heymoa.infrastructure.persistence.search.records.proposal import ProposalIndexRecord

__all__ = ["RelationProgressDao"]

_LINK = AgendaSettleProgressRecord


@component
class RelationProgressDao(BaseDao, RelationProgress):
    @transactional(READ_ONLY)
    def find_linked_proposals(self, note_id: Tsid) -> frozenset[str]:
        linked = current_session().scalar(
            select(LiveProgressRecord.relation_judged).where(LiveProgressRecord.note_id == note_id)
        )
        return frozenset(linked or ())

    @transactional(READ_ONLY)
    def find_ready_proposals(self, note_id: Tsid) -> frozenset[str]:
        index = ProposalIndexRecord
        ready = current_session().scalars(
            select(index.candidate_id).where(
                index.note_id == str(note_id),
                index.embedding_status != EmbeddingStatus.PENDING,
            )
        )
        return frozenset(ready)

    @transactional()
    def save_endpoint_changes(
        self, attempt: AttemptDto, changes: Sequence[EndpointChangeDto]
    ) -> None:
        """끝점 변화를 덧붙이고 시도에 저장했다고 표시합니다.

        표시가 없으면 관계 thread 가 소비한 변화를 회수가 다시 쌓습니다. 이미 적힌 것과 똑같은 변화는
        다시 적지 않고, 행이 없으면 만듭니다.
        """
        session = current_session()
        note_id = attempt.note_id
        opened = session.scalar(
            select(LiveAttemptRecord)
            .where(
                LiveAttemptRecord.run_key == attempt.run_key,
                LiveAttemptRecord.note_id == note_id,
                OPEN,
            )
            .with_for_update()
        )
        if opened is None or opened.record == SAVED_RECORD:
            return
        opened.record = dict(SAVED_RECORD)
        stored = session.scalar(
            select(_LINK.endpoint_changes).where(_LINK.note_id == note_id).with_for_update()
        )
        known = [list(entry) for entry in stored or ()]
        fresh = [
            entry
            for entry in ([c.proposition, str(c.change), str(c.kind), c.revision] for c in changes)
            if entry not in known
        ]
        if stored is not None and not fresh:
            return
        added = literal(fresh, JSONB)
        session.execute(
            insert(_LINK)
            .values(note_id=note_id, endpoint_changes=added)
            .on_conflict_do_update(
                index_elements=[_LINK.note_id],
                set_={"endpoint_changes": _LINK.endpoint_changes.op("||")(added)},
            )
        )

    @transactional(READ_ONLY)
    def find_endpoint_changes(self, note_id: Tsid) -> tuple[EndpointChangeDto, ...]:
        stored = current_session().scalar(
            select(_LINK.endpoint_changes).where(_LINK.note_id == note_id)
        )
        return tuple(
            EndpointChangeDto(p, EndpointChange(c), ProposalKind(k), int(r))
            for p, c, k, r in stored or ()
        )

    @transactional()
    def record_relation_advance(
        self,
        note_id: Tsid,
        advance_key: Tsid,
        batches: int,
        proposal_ids: Sequence[str],
        change_count: int,
    ) -> None:
        session = current_session()
        path = cast(literal(f"$[{change_count} to last]"), JSONPATH)
        moved = session.scalar(
            update(_LINK)
            .where(
                _LINK.note_id == note_id,
                _LINK.relation_advance_key.is_distinct_from(advance_key),
            )
            .values(
                relation_settled_batches=func.greatest(_LINK.relation_settled_batches, batches),
                endpoint_changes=func.jsonb_path_query_array(_LINK.endpoint_changes, path),
                relation_advance_key=advance_key,
            )
            .returning(_LINK.note_id)
        )
        if moved is None or not proposal_ids:
            return
        column = LiveProgressRecord.relation_judged
        session.execute(
            update(LiveProgressRecord)
            .where(LiveProgressRecord.note_id == note_id)
            .values(
                relation_judged=func.array_cat(
                    column, bindparam("linked", list(proposal_ids), type_=column.type)
                )
            )
        )
