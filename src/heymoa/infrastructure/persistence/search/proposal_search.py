"""실시간 lane 이 쌓은 명제 색인(`candidate_index`)에서 명제를 뜻과 표면으로 찾습니다.

두 축을 따로 세워 RRF 로 합칩니다. 의미 축은 임베딩이 채워진 명제만 보고, 표면 축은 임베딩 전 명제도
봅니다 — 임베딩이 밀린 회의라도 낱말이 겹치는 명제는 찾습니다. 한 축이 죽으면 나머지로 답합니다.
"""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import TextClause

from heymoa.application.interfaces.proposal_search import FoundProposal, ProposalSearch
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["PgProposalSearch"]

_BY_MEANING = text(
    """
    SELECT note_id, candidate_id FROM candidate_index
    WHERE note_id = ANY(:note_ids) AND embedding IS NOT NULL
    ORDER BY embedding <=> CAST(:embedding AS vector), candidate_id
    LIMIT :limit
    """
)
_BY_SURFACE = text(
    """
    SELECT note_id, candidate_id FROM candidate_index
    WHERE note_id = ANY(:note_ids) AND similarity(content, :query) >= :threshold
    ORDER BY similarity(content, :query) DESC, candidate_id
    LIMIT :limit
    """
)
"""회의 몇 개로 좁힌 뒤의 전수 계산입니다. 회의 하나의 명제가 100 남짓이라 색인 없이 셉니다(0021)."""


class PgProposalSearch(ProposalSearch):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        threshold: float,
    ) -> None:
        """`threshold` 는 표면 축이 걸어 줄 최소 유사도입니다. 전사 검색의 트라이그램 문턱을 같이 씁니다."""
        self._session_factory = session_factory
        self._embeddings = embeddings
        self._threshold = threshold

    async def find_proposals(self, scope: NoteScope, query: str, limit: int) -> list[FoundProposal]:
        if not scope:
            return []
        settled = await asyncio.gather(
            self._by_meaning(scope, query, limit),
            self._by_surface(scope, query, limit),
            return_exceptions=True,
        )
        found = [result for result in settled if not isinstance(result, BaseException)]
        if not found:
            raise SearchUnavailableError("두 축이 모두 실패했습니다")
        return fuse_lists(found)[:limit]

    async def _by_meaning(self, scope: NoteScope, query: str, limit: int) -> list[FoundProposal]:
        vector = await self._embeddings.aembed_query(query)
        literal = "[" + ",".join(str(value) for value in vector) + "]"
        params = {"note_ids": list(scope.note_ids), "embedding": literal, "limit": limit}
        return await self._rows(_BY_MEANING, params)

    async def _by_surface(self, scope: NoteScope, query: str, limit: int) -> list[FoundProposal]:
        params = {
            "note_ids": list(scope.note_ids),
            "query": query,
            "threshold": self._threshold,
            "limit": limit,
        }
        return await self._rows(_BY_SURFACE, params)

    async def _rows(self, statement: TextClause, params: dict[str, object]) -> list[FoundProposal]:
        async with self._session_factory() as session:
            rows = await session.execute(statement, params)
        return [FoundProposal(note_id=row[0], proposal_id=row[1]) for row in rows.all()]
