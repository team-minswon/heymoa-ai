"""안건 제목 검색 색인입니다. 바뀐 제목만 임베딩하고, 확정에서 사라진 안건은 지웁니다."""

import logging
from dataclasses import asdict, dataclass
from typing import Annotated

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
        current = self._embeddings.model
        stale = [k for k, t in titles.items() if indexed.get(k) != _Indexed(t, current)]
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
            _IndexRow(k, note_id, titles[k], embedded.get(k), self._model_of(k in embedded))
            for k in stale
        ]
        await self._replace(note_id, frozenset(titles), rows)

    def _model_of(self, embedded: bool) -> str | None:
        return self._embeddings.model if embedded else None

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
    def _load_indexed(self, note_id: Tsid) -> dict[Tsid, "_Indexed"]:
        statement = select(_INDEX.agenda_id, _INDEX.title, _INDEX.embedding_model).where(
            _INDEX.note_id == note_id
        )
        return {k: _Indexed(t, model) for k, t, model in current_session().execute(statement)}

    @transactional()
    def _replace(self, note_id: Tsid, alive: frozenset[Tsid], rows: list["_IndexRow"]) -> None:
        session = current_session()
        session.execute(
            delete(_INDEX).where(_INDEX.note_id == note_id, _INDEX.agenda_id.not_in(alive))
        )
        if rows:
            statement = insert(_INDEX).values([asdict(row) for row in rows])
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


@dataclass(frozen=True, slots=True)
class _Indexed:
    """색인에 이미 있는 제목과 그 벡터를 만든 모델입니다. 벡터가 없으면 모델도 없습니다.

    제목과 지금 모델이 같을 때만 다시 임베딩하지 않습니다. 모델을 바꾸면 옛 벡터는 새 검색어 벡터와 다른 공간이라
    다음 쓰기에서 다시 만듭니다.
    """

    title: str
    model: str | None


@dataclass(frozen=True, slots=True)
class _IndexRow:
    """색인에 넣을 행 하나입니다. 칸 이름이 표 칸 이름과 같습니다."""

    agenda_id: Tsid
    note_id: Tsid
    title: str
    embedding: list[float] | None
    embedding_model: str | None
