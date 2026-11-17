"""명제 · 전사 단위 색인의 SQL 문입니다."""

from typing import Any, cast

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Table,
    Text,
    Update,
    any_,
    bindparam,
    case,
    func,
    literal,
    null,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, Insert, insert

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalStatus
from heymoa.domain.value_objects.transcript.unit_kind import UnitKind
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.search.embeddings import (
    DIMENSIONS,
    EmbeddingStatus,
)
from heymoa.infrastructure.persistence.search.records import (
    ProposalIndexRecord,
    TranscriptUnitRecord,
)

__all__ = [
    "ABANDONED_MARK",
    "PROPOSAL",
    "PROPOSALS",
    "UNIT",
    "UNITS",
    "abandon",
    "abandon_candidate",
    "link_batch",
    "proposal_values",
    "revived_query",
    "save_candidate_embedding",
    "save_embedding",
    "save_unit_embedding",
    "upsert_statement",
]

PROPOSAL = ProposalIndexRecord
UNIT = TranscriptUnitRecord
PROPOSALS = cast(Table, ProposalIndexRecord.__table__)
UNITS = cast(Table, TranscriptUnitRecord.__table__)
ABANDONED_MARK = "embedding_abandoned"


def revived_query(note_id: str, vector: list[float], batches: int) -> Any:
    """질의와 가장 가까운 배치 `batches` 개에서 태어난 명제와 그 배치의 순위를 읽습니다."""
    distance = UNIT.embedding.cosine_distance(vector)
    nearest = (
        select(UNIT.candidate_ids, func.row_number().over(order_by=distance).label("place"))
        .where(
            UNIT.note_id == note_id,
            fixed(UNIT.kind, UnitKind.BATCH),
            UNIT.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(batches)
        .cte("nearest")
    )
    revived_id = func.unnest(nearest.c.candidate_ids).column_valued(
        "revived_id", joins_implicitly=True
    )
    return (
        select(revived_id.label("revived_id"), func.min(nearest.c.place).label("place"))
        .select_from(nearest)
        .group_by(revived_id)
        .cte("revived_query")
    )


def link_batch(note_id: str) -> Update:
    """명제를 그것이 태어난 배치에 잇습니다."""
    proposal = bindparam("proposal", type_=Text())
    return (
        update(UNITS)
        .where(
            UNITS.c.note_id == note_id,
            UNITS.c.kind == UnitKind.BATCH.value,
            bindparam("created").between(UNITS.c.from_sequence, UNITS.c.to_sequence),
            ~(proposal == any_(UNITS.c.candidate_ids)),
        )
        .values(candidate_ids=func.array_append(UNITS.c.candidate_ids, proposal))
    )


def save_candidate_embedding() -> Update:
    """명제 벡터를 저장합니다. 그 사이 본문이 바뀌었으면 쓰지 않습니다."""
    return save_embedding(PROPOSALS, PROPOSALS.c.candidate_id).where(
        PROPOSALS.c.content == bindparam("text")
    )


def save_unit_embedding() -> Update:
    return save_embedding(UNITS, UNITS.c.id)


def save_embedding(table: Table, key: Any) -> Update:
    return (
        update(table)
        .where(key == bindparam("key"))
        .values(
            embedding=bindparam("vector", type_=Vector(DIMENSIONS)),
            embedding_model=bindparam("model"),
            embedding_status=EmbeddingStatus.EMBEDDED,
            metadata=table.c.metadata.op("-", return_type=JSONB)(ABANDONED_MARK),
        )
    )


def abandon_candidate() -> Update:
    """명제의 임베딩을 포기로 표시합니다. 임베딩하던 동안 본문이 바뀌었으면 포기하지 않습니다."""
    return abandon(PROPOSALS, PROPOSALS.c.candidate_id).where(
        PROPOSALS.c.content == bindparam("text")
    )


def abandon(table: Table, key: Any) -> Update:
    mark = func.jsonb_build_object(ABANDONED_MARK, "provider_rejected")
    return (
        update(table)
        .where(key == bindparam("key"))
        .values(
            embedding_status=EmbeddingStatus.ABANDONED,
            metadata=table.c.metadata.op("||", return_type=JSONB)(mark),
        )
    )


def upsert_statement() -> Insert:
    statement = insert(ProposalIndexRecord)
    excluded = statement.excluded
    unchanged = PROPOSAL.content == excluded.content
    return statement.on_conflict_do_update(
        index_elements=[PROPOSAL.candidate_id],
        set_={
            "content": excluded.content,
            "revision": excluded.revision,
            "kind": excluded.kind,
            "status": excluded.status,
            "close_reason": excluded.close_reason,
            "embedding": case((unchanged, PROPOSAL.embedding), else_=null()),
            "embedding_model": case((unchanged, PROPOSAL.embedding_model), else_=null()),
            "embedding_status": case(
                (unchanged, PROPOSAL.embedding_status),
                else_=literal(EmbeddingStatus.PENDING),
            ),
            PROPOSALS.c.metadata: case(
                (unchanged, PROPOSALS.c.metadata),
                else_=PROPOSALS.c.metadata.op("-", return_type=JSONB)(ABANDONED_MARK),
            ),
        },
        where=PROPOSAL.revision <= excluded.revision,
    )


def proposal_values(note_id: Tsid, proposal: ProposalDto) -> dict[str, Any]:
    return {
        "candidate_id": str(proposal.id),
        "note_id": str(note_id),
        "created_sequence": proposal.created_sequence,
        "content": proposal.content,
        "embedding": None,
        "embedding_model": None,
        "embedding_status": EmbeddingStatus.PENDING,
        "revision": proposal.revision,
        "kind": proposal.kind.value,
        "status": (ProposalStatus.CLOSED if proposal.closed else ProposalStatus.OPEN).value,
        "close_reason": None,
        "attributes": {},
    }
