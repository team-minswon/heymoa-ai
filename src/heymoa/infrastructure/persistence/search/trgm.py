from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit

__all__ = ["PgTrigramSearch"]

_SEARCH = text(
    """
    SELECT note_id, text, COALESCE(start_ms, 0) AS start_ms,
           similarity(text, :query) AS score
    FROM transcript_units
    WHERE note_id = ANY(:note_ids) AND text % :query
    ORDER BY score DESC, note_id, id
    LIMIT :limit
    """
)
"""`%`가 GIN을 탑니다.

`WHERE similarity(...) >= 문턱`으로 쓰면 전수 계산이라 질의당 5초입니다. 문턱은
`pg_trgm.similarity_threshold`로 세션에 걸고 연산자가 그것을 읽습니다.

"""


_INDEXED = text("SELECT DISTINCT note_id FROM transcript_units WHERE note_id = ANY(:note_ids)")
"""단위가 하나라도 있는 회의입니다. 트라이그램은 임베딩 없이도 본문을 찾으므로 단위가 있으면 찾을 수 있습니다."""


class PgTrigramSearch(TranscriptSearch):
    """표면이 겹치는 말에 셉니다. 짧은 용어와 약어가 여기 걸립니다."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], threshold: float) -> None:
        self._session_factory = session_factory
        self._threshold = threshold

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        if not scope:
            return []
        try:
            async with self._session_factory() as session:
                await session.execute(
                    text("SELECT set_config('pg_trgm.similarity_threshold', :threshold, true)"),
                    {"threshold": str(self._threshold)},
                )
                rows = await session.execute(
                    _SEARCH,
                    {
                        "query": query,
                        "note_ids": list(scope.note_ids),
                        "limit": limit,
                    },
                )
            channels = frozenset({RetrievalChannel.TRIGRAM})
            return [
                RetrievedHit(SearchHit(note_id=r[0], text=r[1], start_ms=r[2]), channels)
                for r in rows.all()
            ]
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        if not note_ids:
            return frozenset()
        try:
            async with self._session_factory() as session:
                rows = await session.execute(_INDEXED, {"note_ids": list(note_ids)})
            return frozenset(row[0] for row in rows.all())
        except Exception as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc
