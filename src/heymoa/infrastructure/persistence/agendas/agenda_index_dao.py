"""안건 제목 검색 색인입니다. 바뀐 제목만 임베딩하고, 확정에서 사라진 안건은 지웁니다."""

import logging
from typing import Annotated, Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaIndex, AgendaReader, FoundAgendaDto
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.agendas.records import AgendaIndexRecord
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import READ_ONLY, current_session
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["AgendaIndexDao"]

logger = logging.getLogger(__name__)

_INDEX = AgendaIndexRecord


@component
class AgendaIndexDao(BaseDao, AgendaIndex, AgendaReader):
    def __init__(
        self,
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings

    async def save_titles(self, note_id: Tsid, agendas: NoteAgendasDto) -> None:
        titles = {a.agenda_id: a.title for a in agendas.agendas if a.agenda_id is not None}
        indexed = await self._load_indexed(note_id)
        stale = [k for k, t in titles.items() if indexed.get(k) != (t, True)]
        vectors: list[list[float]] = []
        if stale:
            try:
                vectors = await self._embeddings.aembed_documents([titles[k] for k in stale])
            except Exception as error:
                # 제목은 남기고 벡터만 비웁니다. 다음 쓰기가 벡터 없는 행을 다시 임베딩합니다
                logger.warning(
                    "안건 제목 임베딩 실패: note_id=%s error=%s", note_id, type(error).__name__
                )
        embedded = dict(zip(stale, vectors, strict=False))
        rows = [
            {
                "agenda_id": k,
                "note_id": note_id,
                "title": titles[k],
                "embedding": embedded.get(k),
                "embedding_model": self._embeddings.model if k in embedded else None,
            }
            for k in stale
        ]
        await self._replace(note_id, frozenset(titles), rows)

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundAgendaDto]:
        if not scope.note_ids:
            return []
        try:
            vector = await self._embeddings.aembed_query(query)
        except Exception as error:
            raise SearchUnavailableError("안건 검색어를 임베딩하지 못했습니다") from error
        return await self._nearest(scope.note_ids, vector, limit)

    @transactional(READ_ONLY)
    def _nearest(
        self, note_ids: tuple[str, ...], vector: list[float], limit: int
    ) -> list[FoundAgendaDto]:
        statement = (
            select(_INDEX.note_id, _INDEX.agenda_id, _INDEX.title)
            .where(_INDEX.note_id.in_(note_ids), _INDEX.embedding.is_not(None))
            .order_by(_INDEX.embedding.cosine_distance(vector), _INDEX.agenda_id)
            .limit(limit)
        )
        return [
            FoundAgendaDto(str(note_id), str(agenda_id), title)
            for note_id, agenda_id, title in current_session().execute(statement)
        ]

    @transactional(READ_ONLY)
    def _load_indexed(self, note_id: Tsid) -> dict[Tsid, tuple[str, bool]]:
        statement = select(_INDEX.agenda_id, _INDEX.title, _INDEX.embedding.is_not(None)).where(
            _INDEX.note_id == note_id
        )
        return {k: (t, has) for k, t, has in current_session().execute(statement)}

    @transactional()
    def _replace(self, note_id: Tsid, alive: frozenset[Tsid], rows: list[dict[str, Any]]) -> None:
        session = current_session()
        session.execute(
            delete(_INDEX).where(_INDEX.note_id == note_id, _INDEX.agenda_id.not_in(alive))
        )
        if rows:
            statement = insert(_INDEX).values(rows)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[_INDEX.agenda_id],
                    set_={
                        "title": statement.excluded.title,
                        "embedding": statement.excluded.embedding,
                        "embedding_model": statement.excluded.embedding_model,
                    },
                )
            )
