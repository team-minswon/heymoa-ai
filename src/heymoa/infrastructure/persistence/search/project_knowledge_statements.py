"""프로젝트 지식 색인의 SQL 문입니다. 트랜잭션은 `project_knowledge_dao.py` 가 갖습니다."""

from collections.abc import Sequence
from typing import Any, cast

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Float,
    Select,
    Table,
    Text,
    and_,
    bindparam,
    case,
    func,
    null,
    or_,
    select,
    true,
)
from sqlalchemy import cast as cast_to
from sqlalchemy.dialects.postgresql import ARRAY, insert

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge_index import (
    ScoreFloorDto,
)
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS
from heymoa.infrastructure.persistence.search.records.project_knowledge_item import (
    ProjectKnowledgeItemRecord,
    ProjectKnowledgeVersionRecord,
)

__all__ = [
    "ITEM",
    "ITEMS",
    "TEXTS",
    "VERSION",
    "advance_version_statement",
    "mark_writing_statement",
    "measure_statement",
    "upsert_items_statement",
    "vector_literal",
]

ITEM = ProjectKnowledgeItemRecord
ITEMS = cast(Table, ProjectKnowledgeItemRecord.__table__)
VERSION = ProjectKnowledgeVersionRecord
TEXTS = ARRAY(Text())


def mark_writing_statement(project_id: str, approval_version: int) -> Any:
    """그 판의 쪽을 쓰기 시작했다고 표시합니다. 더 새 판이 이미 표시돼 있으면 아무 행도 돌려주지 않습니다.

    `replacing_version` 이 그 표시입니다. 늦게 온 옛 판의 쪽이 새 판이 지운 항목을 되살리지 못하게 막습니다.
    """
    statement = insert(VERSION).values(
        project_id=project_id, approval_version=None, replacing_version=approval_version
    )
    return statement.on_conflict_do_update(
        index_elements=[VERSION.project_id],
        set_={"replacing_version": statement.excluded.replacing_version},
        where=VERSION.replacing_version <= statement.excluded.replacing_version,
    ).returning(VERSION.project_id)


def advance_version_statement(project_id: str, approval_version: int) -> Any:
    """적힌 승인 버전보다 클 때만 바꿉니다. 늦게 끝난 옛 따라잡기가 판을 되돌리지 못합니다."""
    statement = insert(VERSION).values(
        project_id=project_id,
        approval_version=approval_version,
        replacing_version=approval_version,
    )
    return statement.on_conflict_do_update(
        index_elements=[VERSION.project_id],
        set_={
            "approval_version": func.greatest(
                VERSION.approval_version, statement.excluded.approval_version
            )
        },
        where=VERSION.replacing_version <= statement.excluded.approval_version,
    )


def upsert_items_statement() -> Any:
    """저장된 것보다 옛 revision 은 쓰지 않습니다. 같으면 산 벡터를 두고, 바뀌었으면 비워서 새로 삽니다."""
    statement = insert(ITEM)
    excluded = statement.excluded
    same = ITEM.revision == excluded.revision
    copied = (
        "revision",
        "kind",
        "content",
        "task_status",
        "assignee_type",
        "assignee_ref",
        "assignee_name",
        "due",
        "evidence",
    )
    return statement.on_conflict_do_update(
        index_elements=[ITEM.project_id, ITEM.item_id],
        set_={
            **{name: excluded[name] for name in copied},
            "embedding": case((same, ITEM.embedding), else_=null()),
            "embedding_model": case((same, ITEM.embedding_model), else_=null()),
        },
        where=ITEM.revision <= excluded.revision,
    )


def measure_statement(
    project_id: Tsid, queries: tuple[str, ...], vectors: list[str], floor: ScoreFloorDto
) -> Select[Any]:
    """질의 전체를 한 번에 잽니다. 프로젝트로 좁히고 나면 질의마다 항목 전체를 재는 전수 계산이면 충분합니다.

    질의 벡터는 `queries` 에서 한 번만 바꿉니다. 맞대는 자리에서 바꾸면 쌍마다 벡터 문자열을 다시 파싱해
    운영 규모(명제 430 × 항목 815)에서 시간의 대부분이 거기 듭니다(APP-847 measure.md). 의미 축이 없으면
    `semantic >= …` 가 참이 아니어서 표면 축으로만 넘습니다. 영벡터의 코사인은 `NaN` 인데 Postgres 는 `NaN` 을
    어느 수보다 크게 비교하므로, 문턱 미달로 따로 빼야 Python 의 비교와 같은 쪽으로 갈립니다.
    """
    given = (
        func.unnest(
            bindparam("texts", list(queries), type_=TEXTS),
            bindparam("embeddings", vectors, type_=TEXTS),
        )
        .table_valued("query_text", "query_embedding", with_ordinality="ordinal")
        .render_derived(name="given")
    )
    asked = (
        select(
            given.c.ordinal,
            given.c.query_text,
            cast_to(given.c.query_embedding, Vector(DIMENSIONS)).label("query_vector"),
        )
        .cte("queries")
        .prefix_with("MATERIALIZED")
    )
    scored = (
        select(
            asked.c.ordinal,
            ITEM.item_id,
            ITEM.revision,
            func.similarity(ITEM.content, asked.c.query_text).label("surface"),
            (1 - ITEM.embedding.cosine_distance(asked.c.query_vector)).label("semantic"),
        )
        .select_from(asked)
        .join(ITEM, true())
        .where(ITEM.project_id == str(project_id))
        .cte("scored")
        # 펼치면 문턱 비교와 결과 칸에서 두 축을 두 번씩 계산합니다. 한 번만 계산하면 시간이 절반입니다.
        .prefix_with("MATERIALIZED")
    )
    return (
        select(scored)
        .where(
            or_(
                scored.c.surface >= floor.surface,
                and_(
                    scored.c.semantic >= floor.semantic, scored.c.semantic != cast_to("NaN", Float)
                ),
            )
        )
        .order_by(scored.c.ordinal, scored.c.item_id)
    )


def vector_literal(vector: Sequence[float]) -> str:
    return str(list(vector))
