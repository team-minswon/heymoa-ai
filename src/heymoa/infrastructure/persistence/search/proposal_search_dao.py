"""실시간 lane 이 쌓은 명제 색인에서 명제를 뜻과 표면으로 찾습니다."""

from collections.abc import Sequence
from functools import partial

from sqlalchemy import Select, func, select

from heymoa.application.interfaces.search.proposal_search import FoundProposalDto, ProposalReader
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Injected, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.records import ProposalIndexRecord
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE, surviving

__all__ = ["ProposalSearchDao"]

_PROPOSAL = ProposalIndexRecord


@component
class ProposalSearchDao(BaseDao, ProposalReader):
    def __init__(
        self,
        database: Injected[TransactionRunner],
        embeddings: Injected[Embeddings],
        threshold: float,
    ) -> None:
        """Args:
        threshold: 표면 축이 걸어 줄 최소 유사도입니다.
        """
        super().__init__(database)
        self._embeddings = embeddings
        self._threshold = threshold

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        if not scope:
            return []
        found = await surviving(
            (
                partial(self._by_meaning, scope, query, limit),
                partial(self._by_surface, scope.note_ids, query, limit),
            )
        )
        if not found:
            raise SearchUnavailableError("두 축이 모두 실패했습니다")
        return fuse_lists(found)[:limit]

    @error_mapped(UNAVAILABLE)
    async def _by_meaning(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        vector = await self._embeddings.aembed_query(query)
        return await self._nearest(scope.note_ids, vector, limit)

    @transactional(READ_ONLY)
    def _nearest(
        self, note_ids: Sequence[str], vector: list[float], limit: int
    ) -> list[FoundProposalDto]:
        statement = (
            _found()
            .where(_PROPOSAL.note_id.in_(note_ids), _PROPOSAL.embedding.is_not(None))
            .order_by(_PROPOSAL.embedding.cosine_distance(vector), _PROPOSAL.candidate_id)
            .limit(limit)
        )
        return _rows(statement)

    @error_mapped(UNAVAILABLE)
    @transactional(READ_ONLY)
    def _by_surface(
        self, note_ids: Sequence[str], query: str, limit: int
    ) -> list[FoundProposalDto]:
        """회의 몇 개로 좁힌 명제를 표면 유사도로 찾습니다."""
        scored = (
            select(
                _PROPOSAL.note_id,
                _PROPOSAL.candidate_id,
                _PROPOSAL.revision,
                func.similarity(_PROPOSAL.content, query).label("score"),
            )
            .where(_PROPOSAL.note_id.in_(note_ids))
            .cte("scored")
            .prefix_with("MATERIALIZED")
        )
        statement = (
            select(scored.c.note_id, scored.c.candidate_id, scored.c.revision)
            .where(scored.c.score >= self._threshold)
            .order_by(scored.c.score.desc(), scored.c.candidate_id)
            .limit(limit)
        )
        return _rows(statement)


def _found() -> Select[tuple[str, str, int]]:
    return select(_PROPOSAL.note_id, _PROPOSAL.candidate_id, _PROPOSAL.revision)


def _rows(statement: Select[tuple[str, str, int]]) -> list[FoundProposalDto]:
    return [
        FoundProposalDto(note_id=note_id, proposal_id=proposal_id, revision=revision)
        for note_id, proposal_id, revision in current_session().execute(statement)
    ]
