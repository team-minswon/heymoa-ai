from collections.abc import Sequence
from typing import Annotated, Any

from sqlalchemy import func, select

from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.search.rows import TranscriptUnitRecord

__all__ = ["PgTrigramSearch"]

_CHANNELS = frozenset({RetrievalChannel.TRIGRAM})

_SCOPE_FIRST_MAX_ROWS = 9000
"""범위 먼저의 중앙 지연이 표 전체 GIN 과 같아지는 범위 행 수입니다. 최악 지연은 모든 범위에서 범위 먼저가 낮습니다
(APP-862 실험, 운영 문턱 0.03). 행 수가 크게 다른 데이터에서 다시 재면 이 값도 바뀝니다."""


@component
class PgTrigramSearch(PgRepository, TranscriptSearch, purpose=Purpose.CHAT):
    """표면이 겹치는 말에 셉니다. 짧은 용어와 약어가 여기 걸립니다."""

    def __init__(self, database: Annotated[Database, Inject], threshold: float) -> None:
        super().__init__(database)
        self._threshold = threshold

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        if not scope:
            return []
        try:
            return await self._matching(scope.note_ids, query, limit)
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        if not note_ids:
            return frozenset()
        try:
            return await self._unit_notes(note_ids)
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    @transactional(READ_ONLY)
    def _matching(self, note_ids: Sequence[str], query: str, limit: int) -> list[RetrievedHit]:
        """범위가 작으면 범위 행부터 뽑고 그 안에서만 `%` 를 겁니다. 크면 표 전체 GIN 을 탑니다.

        플래너는 `%` 가 몇 행을 고를지 추정하지 못합니다. 흔한 글자 조각이면 GIN 이 표 전체에서 후보 수만
        개를 내서, 회의 다섯 개를 찾는데도 71ms 가 듭니다. 범위를 먼저 고정하면 시간이 범위 행 수에
        비례합니다. 문턱(`pg_trgm.similarity_threshold`)은 트랜잭션에 걸고 연산자가 읽습니다.
        """
        session = current_session()
        session.execute(
            select(func.set_config("pg_trgm.similarity_threshold", str(self._threshold), True))
        )
        unit = TranscriptUnitRecord
        in_scope = unit.note_id.in_(note_ids)
        rows = session.scalar(select(func.count()).where(in_scope)) or 0
        if rows <= _SCOPE_FIRST_MAX_ROWS:
            statement = self._scope_first(in_scope, query, limit)
        else:
            statement = (
                select(unit.note_id, unit.text, func.coalesce(unit.start_ms, 0))
                .where(in_scope, unit.text.op("%")(query))
                .order_by(func.similarity(unit.text, query).desc(), unit.note_id, unit.id)
                .limit(limit)
            )
        return [
            RetrievedHit(SearchHit(note_id=note_id, text=body, start_ms=start_ms), _CHANNELS)
            for note_id, body, start_ms in session.execute(statement)
        ]

    def _scope_first(self, in_scope: Any, query: str, limit: int) -> Any:
        """범위 행마다 유사도를 한 번 계산해 문턱으로 거릅니다. `%` 와 같은 판정이고 정렬이 다시 계산하지 않습니다."""
        unit = TranscriptUnitRecord
        scored = (
            select(
                unit.id,
                unit.note_id,
                unit.text,
                unit.start_ms,
                func.similarity(unit.text, query).label("score"),
            )
            .where(in_scope)
            .cte("scope")
            .prefix_with("MATERIALIZED")
        )
        return (
            select(scored.c.note_id, scored.c.text, func.coalesce(scored.c.start_ms, 0))
            .where(scored.c.score >= self._threshold)
            .order_by(scored.c.score.desc(), scored.c.note_id, scored.c.id)
            .limit(limit)
        )

    @transactional(READ_ONLY)
    def _unit_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """단위가 하나라도 있는 회의입니다. 트라이그램은 임베딩 없이도 본문을 찾습니다."""
        unit = TranscriptUnitRecord
        statement = select(unit.note_id).where(unit.note_id.in_(note_ids)).distinct()
        return frozenset(current_session().scalars(statement))
