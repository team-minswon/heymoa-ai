"""실시간 lane 이 쌓은 명제 색인(`candidate_index`)에서 명제를 뜻과 표면으로 찾습니다.

두 축을 따로 세워 RRF 로 합칩니다. 의미 축은 임베딩이 채워진 명제만 보고, 표면 축은 임베딩 전 명제도
봅니다 — 임베딩이 밀린 회의라도 낱말이 겹치는 명제는 찾습니다. 한 축이 죽으면 나머지로 답합니다.
"""

import asyncio
from collections.abc import Sequence
from typing import Annotated

from sqlalchemy import Select, func, select

from heymoa.application.interfaces.proposal_search import FoundProposalDto, ProposalReader
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Inject, component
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
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
        threshold: float,
    ) -> None:
        """`threshold` 는 표면 축이 걸어 줄 최소 유사도입니다. 전사 검색의 트라이그램 문턱을 같이 씁니다."""
        super().__init__(database)
        self._embeddings = embeddings
        self._threshold = threshold

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        if not scope:
            return []
        settled = await asyncio.gather(
            self._by_meaning(scope, query, limit),
            self._by_surface(scope.note_ids, query, limit),
            return_exceptions=True,
        )
        found = surviving(settled)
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
        """회의 몇 개로 좁힌 뒤의 전수 계산입니다. 회의 하나의 명제가 100 남짓이라 색인 없이 셉니다(0021).

        점수는 한 번만 계산합니다. 문턱 비교와 정렬에 같은 식을 두면 Postgres 가 두 번 계산합니다.
        """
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
