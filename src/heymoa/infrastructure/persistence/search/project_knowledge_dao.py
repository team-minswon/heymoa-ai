"""프로젝트 지식 색인입니다. 서버 원본에서 언제든 다시 만들 수 있는 파생 데이터입니다."""

from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Text,
    bindparam,
    delete,
    func,
    select,
    update,
)
from sqlalchemy import cast as cast_to

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ProjectKnowledgeRepository,
    ScoreFloorDto,
)
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Injected, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embedding_rejection import (
    ABANDONED_MODEL,
    embed_each_or_abandon,
)
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS, Embeddings
from heymoa.infrastructure.persistence.search.project_knowledge_statements import (
    ITEM,
    ITEMS,
    VERSION,
    advance_version_statement,
    mark_writing_statement,
    measure_statement,
    upsert_items_statement,
    vector_literal,
)
from heymoa.infrastructure.persistence.search.records import ProposalIndexRecord
from heymoa.infrastructure.persistence.search.records.project_knowledge_item import (
    to_approved_item,
    to_index_row,
)
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["ProjectKnowledgeDao"]


_EVERY_PAIR = ScoreFloorDto(surface=0.0, semantic=1.0)
"""모든 쌍이 넘는 문턱입니다."""


@component
class ProjectKnowledgeDao(BaseDao, ProjectKnowledgeRepository):
    def __init__(
        self,
        database: Injected[TransactionRunner],
        embeddings: Injected[Embeddings],
        embedding_batch: int,
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings
        self._embedding_batch = embedding_batch

    @transactional(READ_ONLY)
    def find_version(self, project_id: Tsid) -> int | None:
        version = current_session().scalar(
            select(VERSION.approval_version).where(VERSION.project_id == str(project_id))
        )
        return None if version is None else int(version)

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        if not await self._write_changes(project_id, approval_version, items, ended):
            return False
        await self._fill_embeddings(project_id)
        return True

    @transactional()
    def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        current_session().execute(advance_version_statement(str(project_id), approval_version))

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        if not references:
            return ()
        loaded = await self._load_items(project_id, references)
        return tuple(loaded[reference] for reference in references if reference in loaded)

    @error_mapped(UNAVAILABLE)
    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        if not queries or not await self._count_items(project_id):
            return tuple(() for _ in queries)
        try:
            vectors = await self._embed(list(queries))
        except Exception as error:
            raise SearchUnavailableError("지식 검색어를 임베딩하지 못했습니다") from error
        return await self._measure(project_id, queries, vectors, _EVERY_PAIR)

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        items = await self._count_items(project_id) if proposals else 0
        if not items:
            return EligibleScoresDto(tuple(() for _ in proposals), 0)
        texts = tuple(proposal.content for proposal in proposals)
        vectors = await self._proposal_vectors(proposals)
        per_query = await self._measure(project_id, texts, vectors, floor)
        return EligibleScoresDto(per_query, len(proposals) * items)

    @transactional(READ_ONLY)
    def _load_items(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> dict[ApprovedReferenceDto, ApprovedItemDto]:
        statement = select(
            ITEM.item_id,
            ITEM.revision,
            ITEM.kind,
            ITEM.content,
            ITEM.task_status,
            ITEM.assignee_type,
            ITEM.assignee_ref,
            ITEM.assignee_name,
            ITEM.due,
            ITEM.evidence,
        ).where(
            ITEM.project_id == str(project_id),
            ITEM.item_id.in_([str(reference.id) for reference in references]),
        )
        items = map(to_approved_item, current_session().execute(statement))
        return {item.reference: item for item in items}

    @transactional(READ_ONLY)
    def _count_items(self, project_id: Tsid) -> int:
        statement = select(func.count()).where(ITEM.project_id == str(project_id))
        return int(current_session().scalar(statement) or 0)

    async def _proposal_vectors(self, proposals: tuple[MeetingProposalDto, ...]) -> list[str]:
        """명제 벡터를 모읍니다. id · revision · 문장이 모두 같은 저장본이 있으면 그것을 쓰고, 없는 명제만 새로 만듭니다."""
        stored = await self._stored_embeddings([str(p.reference.id) for p in proposals])
        keys = [
            (str(proposal.reference.id), proposal.reference.revision, proposal.content)
            for proposal in proposals
        ]
        missing = [index for index, key in enumerate(keys) if key not in stored]
        bought = iter(await self._embed([proposals[index].content for index in missing]))
        return [stored[key] if key in stored else next(bought) for key in keys]

    @transactional(READ_ONLY)
    def _stored_embeddings(self, ids: list[str]) -> dict[tuple[str, int, str], str]:
        """이미 만든 명제 임베딩을 읽습니다. 같은 모델로 만든 것만 씁니다."""
        proposal = ProposalIndexRecord
        statement = select(
            proposal.candidate_id,
            proposal.revision,
            proposal.content,
            cast_to(proposal.embedding, Text),
        ).where(
            proposal.candidate_id.in_(ids),
            proposal.embedding.is_not(None),
            proposal.embedding_model == self._embeddings.model,
        )
        return {
            (candidate_id, int(revision), content): vector
            for candidate_id, revision, content, vector in current_session().execute(statement)
        }

    async def _embed(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        vectors = await self._embeddings.aembed_documents(texts)
        if len(vectors) != len(texts):
            raise ValueError("질의 임베딩 수가 질의 수와 다릅니다")
        return [vector_literal(vector) for vector in vectors]

    @transactional(READ_ONLY)
    def _measure(
        self,
        project_id: Tsid,
        queries: tuple[str, ...],
        vectors: list[str],
        floor: ScoreFloorDto,
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        measured: list[list[KnowledgeScoreDto]] = [[] for _ in queries]
        references: dict[tuple[str, int], ApprovedReferenceDto] = {}
        statement = measure_statement(project_id, queries, vectors, floor)
        for ordinal, item_id, revision, surface, semantic in current_session().execute(statement):
            key = (item_id, int(revision))
            if key not in references:
                references[key] = ApprovedReferenceDto(parse_tsid(item_id), key[1])
            measured[int(ordinal) - 1].append(
                KnowledgeScoreDto(
                    references[key],
                    float(surface),
                    None if semantic is None else float(semantic),
                )
            )
        return tuple(tuple(axes) for axes in measured)

    @transactional()
    def _write_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        """쓰기 시작한 판을 표시하고 끝난 항목을 지운 뒤 바뀐 항목을 덮어씁니다.

        Returns:
            더 새 판이 이미 표시돼 있으면 아무것도 쓰지 않고 False 입니다.
        """
        session = current_session()
        if session.scalar(mark_writing_statement(str(project_id), approval_version)) is None:
            return False
        if ended:
            session.execute(
                delete(ITEM).where(
                    ITEM.project_id == str(project_id),
                    ITEM.item_id.in_([str(item_id) for item_id in ended]),
                )
            )
        if items:
            session.execute(
                upsert_items_statement(), [to_index_row(project_id, item) for item in items]
            )
        return True

    async def _fill_embeddings(self, project_id: Tsid) -> None:
        """임베딩이 없는 행을 묶음으로 채웁니다. 제공자가 입력을 거절한 행은 포기로 남깁니다.

        Raises:
            ValueError: 받은 벡터 수가 본문 수와 다를 때입니다.
        """
        while pending := await self._load_unembedded(project_id):
            vectors = await embed_each_or_abandon(
                self._embeddings, [content for _, content in pending]
            )
            await self._save_embeddings(
                [
                    {
                        "project": str(project_id),
                        "item": item_id,
                        "body": content,
                        "vector": vector,
                        "model": self._embeddings.model if vector is not None else ABANDONED_MODEL,
                    }
                    for (item_id, content), vector in zip(pending, vectors, strict=True)
                ]
            )

    @transactional(READ_ONLY)
    def _load_unembedded(self, project_id: Tsid) -> list[tuple[str, str]]:
        statement = (
            select(ITEM.item_id, ITEM.content)
            .where(
                ITEM.project_id == str(project_id),
                ITEM.embedding.is_(None),
                ITEM.embedding_model.is_(None),
            )
            .order_by(ITEM.item_id)
            .limit(self._embedding_batch)
        )
        return list(current_session().execute(statement).tuples())

    @transactional()
    def _save_embeddings(self, rows: list[dict[str, Any]]) -> None:
        """벡터를 저장합니다. 그 사이 본문이 바뀐 행은 쓰지 않습니다."""
        statement = (
            update(ITEMS)
            .where(
                ITEMS.c.project_id == bindparam("project"),
                ITEMS.c.item_id == bindparam("item"),
                ITEMS.c.content == bindparam("body"),
            )
            .values(
                embedding=bindparam("vector", type_=Vector(DIMENSIONS)),
                embedding_model=bindparam("model"),
            )
        )
        current_session().execute(statement, rows)
