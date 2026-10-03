"""프로젝트 지식 색인입니다. 서버 원본에서 언제든 다시 만들 수 있는 파생 데이터입니다."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.meeting_analysis.input import MeetingProposal
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge_index import (
    AxisFloor,
    EligibleAxes,
    KnowledgeAxes,
    ProjectKnowledgeIndex,
)
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.rows.project_knowledge_item import (
    to_approved_item,
    to_index_row,
)

__all__ = ["PgProjectKnowledgeIndex"]

_LOCK = text("SELECT pg_advisory_xact_lock(hashtext(:key))")
"""같은 프로젝트의 행 교체를 한 번에 하나로 둡니다. 트랜잭션이 끝나면 풀립니다."""

_MARK_REPLACING = text(
    "INSERT INTO project_knowledge_versions (project_id, approval_version, replacing_version) "
    "VALUES (:project_id, NULL, :approval_version) "
    "ON CONFLICT (project_id) DO UPDATE "
    "SET approval_version = NULL, replacing_version = excluded.replacing_version "
    "WHERE project_knowledge_versions.replacing_version <= excluded.replacing_version "
    "RETURNING project_id"
)
"""행을 바꾸는 트랜잭션 안에서 적습니다. 마지막으로 행을 바꾼 교체가 누구인지가 여기 남습니다.
이미 더 새 승인 버전이 행을 바꿨으면 아무 행도 돌려주지 않아, 늦게 온 옛 교체가 색인을 되돌리지 못합니다."""

_DELETE_MISSING = text(
    "DELETE FROM project_knowledge_index "
    "WHERE project_id = :project_id AND NOT (item_id = ANY(CAST(:item_ids AS text[])))"
)

_UPSERT = text(
    """
    INSERT INTO project_knowledge_index
        (project_id, item_id, revision, kind, content, task_status,
         assignee_type, assignee_ref, assignee_name, due, evidence)
    VALUES (:project_id, :item_id, :revision, :kind, :content, :task_status,
            :assignee_type, :assignee_ref, :assignee_name, :due,
            CAST(:evidence AS text[]))
    ON CONFLICT (project_id, item_id) DO UPDATE
    SET revision = excluded.revision,
        kind = excluded.kind,
        content = excluded.content,
        task_status = excluded.task_status,
        assignee_type = excluded.assignee_type,
        assignee_ref = excluded.assignee_ref,
        assignee_name = excluded.assignee_name,
        due = excluded.due,
        evidence = excluded.evidence,
        embedding = CASE WHEN project_knowledge_index.revision = excluded.revision
                         THEN project_knowledge_index.embedding END,
        embedding_model = CASE WHEN project_knowledge_index.revision = excluded.revision
                               THEN project_knowledge_index.embedding_model END
    """
)
"""revision 이 그대로면 산 벡터를 둡니다. 바뀌었으면 비워서 새로 삽니다."""

_PENDING = text(
    "SELECT item_id, content FROM project_knowledge_index "
    "WHERE project_id = :project_id AND embedding IS NULL ORDER BY item_id LIMIT :limit"
)
_SAVE_EMBEDDING = text(
    "UPDATE project_knowledge_index "
    "SET embedding = CAST(:embedding AS vector), embedding_model = :model "
    "WHERE project_id = :project_id AND item_id = :item_id AND content = :content"
)
"""그 사이 본문이 바뀌었으면 안 씁니다. 옛 본문의 벡터를 물면 의미 축이 거짓입니다."""

_LOAD_VERSION = text(
    "SELECT approval_version FROM project_knowledge_versions WHERE project_id = :project_id"
)
_SAVE_VERSION = text(
    "UPDATE project_knowledge_versions SET approval_version = replacing_version "
    "WHERE project_id = :project_id AND replacing_version = :approval_version"
)
"""그 사이 다른 교체가 행을 바꿨으면 아무것도 쓰지 않습니다. 버전은 행을 마지막에 바꾼 교체의 것입니다."""

_COUNT_ITEMS = text("SELECT count(*) FROM project_knowledge_index WHERE project_id = :project_id")
_LOAD_ITEMS = text(
    "SELECT item_id, revision, kind, content, task_status, "
    "assignee_type, assignee_ref, assignee_name, due, evidence "
    "FROM project_knowledge_index "
    "WHERE project_id = :project_id AND item_id = ANY(CAST(:item_ids AS text[]))"
)
_MEASURE = text(
    """
    WITH queries AS MATERIALIZED (
        SELECT ordinal, query_text, CAST(query_embedding AS vector) AS query_vector
        FROM unnest(CAST(:texts AS text[]), CAST(:embeddings AS text[]))
             WITH ORDINALITY AS given(query_text, query_embedding, ordinal)
    ),
    scored AS (
        SELECT queries.ordinal,
               item.item_id,
               item.revision,
               similarity(item.content, queries.query_text) AS surface,
               CASE WHEN item.embedding IS NULL THEN NULL
                    ELSE 1 - (item.embedding <=> queries.query_vector) END AS semantic
        FROM queries CROSS JOIN project_knowledge_index AS item
        WHERE item.project_id = :project_id
    )
    SELECT * FROM scored
    WHERE surface >= :surface OR (semantic >= :semantic AND semantic <> 'NaN')
    ORDER BY ordinal, item_id
    """
)
"""질의 전체를 한 번에 잽니다. 프로젝트로 좁히고 나면 질의마다 항목 전체를 재는 전수 계산이면 충분합니다.

질의 벡터는 `queries` 에서 한 번만 바꿉니다. 맞대는 자리에서 바꾸면 쌍마다 벡터 문자열을 다시 파싱해
운영 규모(명제 430 × 항목 815)에서 시간의 대부분이 거기 듭니다(APP-847 measure.md). 의미 축이 없으면
`semantic >= …` 가 참이 아니어서 표면 축으로만 넘습니다. 영벡터의 코사인은 `NaN` 인데 Postgres 는 `NaN` 을
어느 수보다 크게 비교하므로, 문턱 미달로 따로 빼야 Python 의 비교와 같은 쪽으로 갈립니다.
"""

_STORED_EMBEDDINGS = text(
    "SELECT candidate_id, revision, content, CAST(embedding AS text) FROM candidate_index "
    "WHERE candidate_id = ANY(CAST(:ids AS text[])) AND embedding IS NOT NULL "
    "AND embedding_model = :model"
)
"""실시간 분류가 이미 산 명제 임베딩입니다(APP-856). 같은 모델로 만든 것만 씁니다."""

_EVERY_PAIR = AxisFloor(surface=0.0, semantic=1.0)
"""`similarity()` 는 0 이상이라 표면 문턱 0 이면 모든 쌍이 넘습니다."""


class PgProjectKnowledgeIndex(ProjectKnowledgeIndex):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        embedding_batch: int,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        self._embedding_batch = embedding_batch

    async def load_version(self, project_id: Tsid) -> int | None:
        async with self._session_factory() as session:
            version = await session.scalar(_LOAD_VERSION, {"project_id": str(project_id)})
        return None if version is None else int(version)

    async def replace_items(
        self, project_id: Tsid, approval_version: int, items: tuple[ApprovedItem, ...]
    ) -> None:
        if not await self._replace_rows(project_id, approval_version, items):
            return
        await self._fill_embeddings(project_id)
        async with self._session_factory() as session, session.begin():
            await session.execute(
                _SAVE_VERSION,
                {"project_id": str(project_id), "approval_version": approval_version},
            )

    async def load_items(
        self, project_id: Tsid, references: tuple[ApprovedReference, ...]
    ) -> tuple[ApprovedItem, ...]:
        if not references:
            return ()
        async with self._session_factory() as session:
            rows = await session.execute(
                _LOAD_ITEMS,
                {
                    "project_id": str(project_id),
                    "item_ids": [str(reference.id) for reference in references],
                },
            )
            loaded = {item.reference: item for item in map(to_approved_item, rows)}
        return tuple(loaded[reference] for reference in references if reference in loaded)

    async def measure_axes(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeAxes, ...], ...]:
        if not queries or not await self._count_items(project_id):
            return tuple(() for _ in queries)
        vectors = await self._embed(list(queries))
        return await self._measure(project_id, queries, vectors, _EVERY_PAIR)

    async def measure_eligible(
        self, project_id: Tsid, proposals: tuple[MeetingProposal, ...], floor: AxisFloor
    ) -> EligibleAxes:
        items = await self._count_items(project_id) if proposals else 0
        if not items:
            return EligibleAxes(tuple(() for _ in proposals), 0)
        texts = tuple(proposal.content for proposal in proposals)
        vectors = await self._proposal_vectors(proposals)
        per_query = await self._measure(project_id, texts, vectors, floor)
        return EligibleAxes(per_query, len(proposals) * items)

    async def _count_items(self, project_id: Tsid) -> int:
        async with self._session_factory() as session:
            count = await session.scalar(_COUNT_ITEMS, {"project_id": str(project_id)})
        return int(count or 0)

    async def _proposal_vectors(self, proposals: tuple[MeetingProposal, ...]) -> list[str]:
        """저장본이 있는 명제는 그것을 쓰고, 없는 명제만 삽니다.

        id·revision·문장이 모두 같아야 저장본입니다. 검토 화면에서 문장이 바뀌면 revision 이 올라
        옛 문장의 임베딩을 쓰지 않습니다.
        """
        async with self._session_factory() as session:
            rows = await session.execute(
                _STORED_EMBEDDINGS,
                {
                    "ids": [str(proposal.reference.id) for proposal in proposals],
                    "model": self._embeddings.model,
                },
            )
            stored = {
                (candidate_id, int(revision), content): vector
                for candidate_id, revision, content, vector in rows
            }
        keys = [
            (str(proposal.reference.id), proposal.reference.revision, proposal.content)
            for proposal in proposals
        ]
        missing = [index for index, key in enumerate(keys) if key not in stored]
        bought = iter(await self._embed([proposals[index].content for index in missing]))
        return [stored[key] if key in stored else next(bought) for key in keys]

    async def _embed(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        vectors = await self._embeddings.aembed_documents(texts)
        if len(vectors) != len(texts):
            raise ValueError("질의 임베딩 수가 질의 수와 다릅니다")
        return [_literal(vector) for vector in vectors]

    async def _measure(
        self,
        project_id: Tsid,
        queries: tuple[str, ...],
        vectors: list[str],
        floor: AxisFloor,
    ) -> tuple[tuple[KnowledgeAxes, ...], ...]:
        async with self._session_factory() as session:
            rows = await session.execute(
                _MEASURE,
                {
                    "project_id": str(project_id),
                    "texts": list(queries),
                    "embeddings": vectors,
                    "surface": floor.surface,
                    "semantic": floor.semantic,
                },
            )
            measured: list[list[KnowledgeAxes]] = [[] for _ in queries]
            for ordinal, item_id, revision, surface, semantic in rows:
                measured[int(ordinal) - 1].append(
                    KnowledgeAxes(
                        ApprovedReference(parse_tsid(item_id), int(revision)),
                        float(surface),
                        None if semantic is None else float(semantic),
                    )
                )
        return tuple(tuple(axes) for axes in measured)

    async def _replace_rows(
        self, project_id: Tsid, approval_version: int, items: tuple[ApprovedItem, ...]
    ) -> bool:
        """교체 표시와 행 교체를 한 트랜잭션에서 합니다. 표시가 곧 마지막으로 행을 바꾼 교체입니다.

        이미 더 새 승인 버전이 행을 바꿨으면 아무것도 바꾸지 않고 거짓입니다.
        """
        rows = [to_index_row(project_id, item) for item in items]
        key = {"project_id": str(project_id)}
        async with self._session_factory() as session, session.begin():
            await session.execute(_LOCK, {"key": f"project-knowledge-index:{project_id}"})
            marked = await session.scalar(
                _MARK_REPLACING, {**key, "approval_version": approval_version}
            )
            if marked is None:
                return False
            await session.execute(
                _DELETE_MISSING, {**key, "item_ids": [row["item_id"] for row in rows]}
            )
            if rows:
                # 행마다 한 문장을 executemany 한 번으로 보냅니다. 승인 버전이 바뀐 따라잡기에서만 돕니다.
                await session.execute(_UPSERT, rows)
        return True

    async def _fill_embeddings(self, project_id: Tsid) -> None:
        """임베딩이 없는 행을 묶음으로 채웁니다.

        벡터 수가 본문 수와 다르면 어느 벡터가 어느 본문 것인지 알 수 없어 하나도 적지 않고 실패합니다.
        """
        # 제공자 요청 크기 상한(index_embedding_batch)만큼 묶어 사므로 묶음 수만큼 돕니다.
        while True:
            async with self._session_factory() as session:
                pending = (
                    await session.execute(
                        _PENDING, {"project_id": str(project_id), "limit": self._embedding_batch}
                    )
                ).all()
            if not pending:
                return
            vectors = await self._embeddings.aembed_documents([content for _, content in pending])
            if len(vectors) != len(pending):
                raise ValueError("본문 임베딩 수가 본문 수와 다릅니다")
            rows: list[dict[str, Any]] = [
                {
                    "project_id": str(project_id),
                    "item_id": item_id,
                    "content": content,
                    "embedding": _literal(vector),
                    "model": self._embeddings.model,
                }
                for (item_id, content), vector in zip(pending, vectors, strict=True)
            ]
            async with self._session_factory() as session, session.begin():
                await session.execute(_SAVE_EMBEDDING, rows)


def _literal(vector: Sequence[float]) -> str:
    return str(list(vector))
