"""회의 중 관계 thread 의 진행입니다. 본 명제 목록은 실시간 진행 표, 끝점 변화는 연결 진행 표에 둡니다."""

from collections.abc import Sequence

from sqlalchemy import bindparam, cast, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH, insert

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.live.records import LiveProgressRecord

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

    @transactional()
    def mark_linked_proposals(self, note_id: Tsid, proposal_ids: Sequence[str]) -> None:
        column = LiveProgressRecord.relation_judged
        current_session().execute(
            update(LiveProgressRecord)
            .where(LiveProgressRecord.note_id == note_id)
            .values(
                relation_judged=func.array_cat(
                    column, bindparam("linked", list(proposal_ids), type_=column.type)
                )
            )
        )

    @transactional()
    def save_endpoint_changes(
        self, note_id: Tsid, changes: Sequence[tuple[str, EndpointChange]]
    ) -> None:
        added = literal([[p, str(c)] for p, c in changes], JSONB)
        current_session().execute(
            insert(_LINK)
            .values(note_id=note_id, endpoint_changes=added)
            .on_conflict_do_update(
                index_elements=[_LINK.note_id],
                set_={"endpoint_changes": _LINK.endpoint_changes.op("||")(added)},
            )
        )

    @transactional(READ_ONLY)
    def find_endpoint_changes(self, note_id: Tsid) -> tuple[tuple[str, EndpointChange], ...]:
        stored = current_session().scalar(
            select(_LINK.endpoint_changes).where(_LINK.note_id == note_id)
        )
        return tuple((p, EndpointChange(c)) for p, c in stored or ())

    @transactional()
    def drop_endpoint_changes(self, note_id: Tsid, count: int) -> None:
        if count <= 0:
            return
        path = cast(literal(f"$[{count} to last]"), JSONPATH)
        rest = func.jsonb_path_query_array(_LINK.endpoint_changes, path)
        current_session().execute(
            update(_LINK).where(_LINK.note_id == note_id).values(endpoint_changes=rest)
        )
