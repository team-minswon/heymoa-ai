"""회의록 항목 색인입니다 (APP-1462). 서버 원본에서 언제든 다시 만들 수 있는 파생 데이터입니다.

쓰기·판 표시·판 올리기는 프로젝트 지식 색인(`project_knowledge_dao`)과 같은 규칙입니다.
"""

import json
from collections.abc import Sequence
from typing import Annotated, Any, cast

from pgvector.sqlalchemy import Vector
from sqlalchemy import Table, Text, bindparam, case, func, null, select, tuple_, update
from sqlalchemy import cast as cast_to
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.meeting_record import MeetingRecordItemDto, MeetingRecordScoreDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.meeting_record_index import MeetingRecordIndexRepository
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS, Embeddings
from heymoa.infrastructure.persistence.search.records import ProposalIndexRecord
from heymoa.infrastructure.persistence.search.records.meeting_record_item import (
    MeetingRecordItemRecord,
    MeetingRecordVersionRecord,
)
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["MeetingRecordDao"]

_ITEM = MeetingRecordItemRecord
_ITEMS = cast(Table, MeetingRecordItemRecord.__table__)
_VERSION = MeetingRecordVersionRecord


@component
class MeetingRecordDao(BaseDao, MeetingRecordIndexRepository):
    def __init__(
        self,
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
        embedding_batch: int,
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings
        self._embedding_batch = embedding_batch

    @transactional(READ_ONLY)
    def find_version(self, project_id: Tsid) -> int | None:
        version = current_session().scalar(
            select(_VERSION.approval_version).where(_VERSION.project_id == str(project_id))
        )
        return None if version is None else int(version)

    async def apply_changes(
        self, project_id: Tsid, approval_version: int, items: tuple[MeetingRecordItemDto, ...]
    ) -> bool:
        if not await self._write_changes(project_id, approval_version, items):
            return False
        await self._fill_embeddings(project_id)
        return True

    @transactional()
    def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        current_session().execute(_advance_version(str(project_id), approval_version))

    @error_mapped(UNAVAILABLE)
    async def find_scores(
        self, note_ids: Sequence[str], query: str
    ) -> tuple[MeetingRecordScoreDto, ...]:
        scope = sorted(set(note_ids))
        if not scope or not await self._count_items(scope):
            return ()
        try:
            vectors = await self._embeddings.aembed_documents([query])
        except Exception as error:
            raise SearchUnavailableError("회의록 검색어를 임베딩하지 못했습니다") from error
        if len(vectors) != 1:
            raise SearchUnavailableError("회의록 검색어 임베딩 수가 질의 수와 다릅니다")
        return await self._measure(scope, query, str(list(vectors[0])))

    @transactional(READ_ONLY)
    def _count_items(self, note_ids: list[str]) -> int:
        statement = select(func.count()).where(_ITEM.note_id.in_(note_ids))
        return int(current_session().scalar(statement) or 0)

    @transactional(READ_ONLY)
    def _measure(
        self, note_ids: list[str], query: str, vector: str
    ) -> tuple[MeetingRecordScoreDto, ...]:
        """노트로 좁힌 항목 전체를 잽니다. 좁히고 나면 회의마다 수십 개라 전수 계산이면 충분합니다."""
        query_vector = cast_to(bindparam("query_vector", vector, type_=Text), Vector(DIMENSIONS))
        statement = (
            select(
                _ITEM.note_id,
                _ITEM.item_id,
                _ITEM.revision,
                func.similarity(_ITEM.content, query).label("surface"),
                (1 - _ITEM.embedding.cosine_distance(query_vector)).label("semantic"),
            )
            .where(_ITEM.note_id.in_(note_ids))
            .order_by(_ITEM.item_id)
        )
        return tuple(
            MeetingRecordScoreDto(
                parse_tsid(note_id),
                parse_tsid(item_id),
                int(revision),
                float(surface),
                None if semantic is None else float(semantic),
            )
            for note_id, item_id, revision, surface, semantic in current_session().execute(
                statement
            )
        )

    @transactional()
    def _write_changes(
        self, project_id: Tsid, approval_version: int, items: tuple[MeetingRecordItemDto, ...]
    ) -> bool:
        """쓰기 시작한 판을 표시하고 항목을 덮어씁니다. 더 새 판이 이미 표시돼 있으면 쓰지 않고 거짓입니다."""
        session = current_session()
        if session.scalar(_mark_writing(str(project_id), approval_version)) is None:
            return False
        if items:
            session.execute(_upsert_items(), [_index_row(project_id, item) for item in items])
        return True

    async def _fill_embeddings(self, project_id: Tsid) -> None:
        """임베딩이 없는 행을 묶음으로 채웁니다. 같은 노트 명제의 벡터가 있으면 그것을 쓰고 나머지만 삽니다.

        벡터 수가 본문 수와 다르면 어느 벡터가 어느 본문 것인지 알 수 없어 하나도 적지 않고 실패합니다.
        """
        while pending := await self._load_unembedded(project_id):
            stored = await self._proposal_vectors(pending)
            missing = [row for row in pending if (row[1], row[2]) not in stored]
            bought = (
                await self._embeddings.aembed_documents([content for _, _, content in missing])
                if missing
                else []
            )
            if len(bought) != len(missing):
                raise ValueError("본문 임베딩 수가 본문 수와 다릅니다")
            vectors = {
                item: list(vector) for (item, _, _), vector in zip(missing, bought, strict=True)
            }
            await self._save_embeddings(
                [
                    {
                        "project": str(project_id),
                        "item": item,
                        "body": content,
                        "vector": vectors[item] if item in vectors else stored[(note, content)],
                    }
                    for item, note, content in pending
                ]
            )

    @transactional(READ_ONLY)
    def _load_unembedded(self, project_id: Tsid) -> list[tuple[str, str, str]]:
        statement = (
            select(_ITEM.item_id, _ITEM.note_id, _ITEM.content)
            .where(_ITEM.project_id == str(project_id), _ITEM.embedding.is_(None))
            .order_by(_ITEM.item_id)
            .limit(self._embedding_batch)
        )
        return list(current_session().execute(statement).tuples())

    @transactional(READ_ONLY)
    def _proposal_vectors(
        self, pending: list[tuple[str, str, str]]
    ) -> dict[tuple[str, str], list[float]]:
        """같은 노트에서 같은 문장으로 실시간 분류가 이미 산 명제 벡터입니다. 같은 모델로 만든 것만 씁니다.

        AI 가 제안한 문장을 사람이 그대로 승인한 항목이 여기 걸립니다.
        """
        proposal = ProposalIndexRecord
        keys = sorted({(note, content) for _, note, content in pending})
        statement = select(
            proposal.note_id, proposal.content, cast_to(proposal.embedding, Text)
        ).where(
            proposal.note_id.in_(sorted({note for note, _ in keys})),
            tuple_(proposal.note_id, proposal.content).in_(keys),
            proposal.embedding.is_not(None),
            proposal.embedding_model == self._embeddings.model,
        )
        return {
            (note, content): json.loads(vector)
            for note, content, vector in current_session().execute(statement)
        }

    @transactional()
    def _save_embeddings(self, rows: list[dict[str, Any]]) -> None:
        """그 사이 본문이 바뀌었으면 안 씁니다. 옛 본문의 벡터를 물면 의미 축이 거짓입니다."""
        statement = (
            update(_ITEMS)
            .where(
                _ITEMS.c.project_id == bindparam("project"),
                _ITEMS.c.item_id == bindparam("item"),
                _ITEMS.c.content == bindparam("body"),
            )
            .values(
                embedding=bindparam("vector", type_=Vector(DIMENSIONS)),
                embedding_model=self._embeddings.model,
            )
        )
        current_session().execute(statement, rows)


def _index_row(project_id: Tsid, item: MeetingRecordItemDto) -> dict[str, Any]:
    return {
        "project_id": str(project_id),
        "item_id": str(item.item_id),
        "note_id": str(item.note_id),
        "revision": item.revision,
        "content": item.content,
    }


def _mark_writing(project_id: str, approval_version: int) -> Any:
    """그 판의 쪽을 쓰기 시작했다고 표시합니다. 더 새 판이 이미 표시돼 있으면 아무 행도 돌려주지 않습니다."""
    statement = insert(_VERSION).values(
        project_id=project_id, approval_version=None, replacing_version=approval_version
    )
    return statement.on_conflict_do_update(
        index_elements=[_VERSION.project_id],
        set_={"replacing_version": statement.excluded.replacing_version},
        where=_VERSION.replacing_version <= statement.excluded.replacing_version,
    ).returning(_VERSION.project_id)


def _advance_version(project_id: str, approval_version: int) -> Any:
    """적힌 승인 버전보다 클 때만 바꿉니다. 늦게 끝난 옛 따라잡기가 판을 되돌리지 못합니다."""
    statement = insert(_VERSION).values(
        project_id=project_id,
        approval_version=approval_version,
        replacing_version=approval_version,
    )
    return statement.on_conflict_do_update(
        index_elements=[_VERSION.project_id],
        set_={
            "approval_version": func.greatest(
                _VERSION.approval_version, statement.excluded.approval_version
            )
        },
        where=_VERSION.replacing_version <= statement.excluded.approval_version,
    )


def _upsert_items() -> Any:
    """저장된 것보다 옛 revision 은 쓰지 않습니다. 같으면 산 벡터를 두고, 바뀌었으면 비워서 새로 삽니다."""
    statement = insert(_ITEM)
    excluded = statement.excluded
    same = _ITEM.revision == excluded.revision
    return statement.on_conflict_do_update(
        index_elements=[_ITEM.project_id, _ITEM.item_id],
        set_={
            "note_id": excluded.note_id,
            "revision": excluded.revision,
            "content": excluded.content,
            "embedding": case((same, _ITEM.embedding), else_=null()),
            "embedding_model": case((same, _ITEM.embedding_model), else_=null()),
        },
        where=_ITEM.revision <= excluded.revision,
    )
