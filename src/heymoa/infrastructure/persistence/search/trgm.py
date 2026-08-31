from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope, SearchHit

__all__ = ["PgTrigramSearch"]

_SEARCH = text(
    """
    SELECT note_id, text,
           COALESCE(CAST(metadata->>'start_ms' AS bigint), 0) AS start_ms,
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

**`start_ms` 는 커터가 자른 조각에만 있습니다.** 실시간 배치는 sequence 로 서 있고
분석 lane 의 시각을 안 갖습니다 — 그 행은 0 으로 나갑니다.
"""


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
