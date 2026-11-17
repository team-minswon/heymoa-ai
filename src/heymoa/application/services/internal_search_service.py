"""server 가 외부 에이전트 대신 부르는 대상별 검색을 담습니다. 받은 범위 안에서만 찾습니다."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import AgendaReader, FoundAgendaDto
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    ProjectKnowledgeRepository,
)
from heymoa.application.interfaces.search.meeting_record_index import MeetingRecordIndexRepository
from heymoa.application.interfaces.search.proposal_search import FoundProposalDto, ProposalReader
from heymoa.application.interfaces.search.transcript_search import TranscriptReader
from heymoa.application.policies.retrieval import InternalSearchPolicy
from heymoa.application.services.rank_fusion import fuse_axes
from heymoa.domain.exceptions import SearchLimitError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo

__all__ = ["InternalSearchService", "KnowledgeHitDto", "MeetingRecordHitDto"]


@dataclass(frozen=True, slots=True)
class KnowledgeHitDto:
    """검색에 걸린 프로젝트와 승인 항목입니다."""

    project_id: Tsid
    reference: ApprovedReferenceDto


@dataclass(frozen=True, slots=True)
class MeetingRecordHitDto:
    """검색에 걸린 회의와 회의록 항목(그 판)입니다."""

    note_id: Tsid
    item_id: Tsid
    revision: int


class InternalSearchService:
    """대상별 검색을 가까운 순서로 돌려줍니다. 순위는 그 대상 안에서만 뜻이 있습니다.

    Raises:
        SearchUnavailableError: 검색을 쓸 수 없을 때 포트의 예외를 그대로 올립니다.
    """

    def __init__(
        self,
        transcripts: TranscriptReader,
        proposals: ProposalReader,
        agendas: AgendaReader,
        knowledge: ProjectKnowledgeRepository,
        records: MeetingRecordIndexRepository,
        policy: InternalSearchPolicy,
    ) -> None:
        self._transcripts = transcripts
        self._proposals = proposals
        self._agendas = agendas
        self._knowledge = knowledge
        self._records = records
        self._policy = policy

    async def search_transcripts(
        self, query: str, note_ids: Sequence[str], limit: int | None
    ) -> list[SearchHitVo]:
        found = await self._transcripts.find_similar(
            NoteScopeVo(tuple(note_ids)), query, self._limit_of(limit)
        )
        return [retrieved.hit for retrieved in found]

    async def search_proposals(
        self, query: str, note_ids: Sequence[str], limit: int | None
    ) -> list[FoundProposalDto]:
        return await self._proposals.find_similar(
            NoteScopeVo(tuple(note_ids)), query, self._limit_of(limit)
        )

    async def search_agendas(
        self, query: str, note_ids: Sequence[str], limit: int | None
    ) -> list[FoundAgendaDto]:
        return await self._agendas.find_similar(
            NoteScopeVo(tuple(note_ids)), query, self._limit_of(limit)
        )

    async def search_knowledge(
        self, query: str, project_ids: Sequence[Tsid], limit: int | None
    ) -> list[KnowledgeHitDto]:
        """프로젝트마다 표면형·의미 축을 재서 모은 뒤 두 축 순위를 RRF 로 합칩니다.

        의미 축이 없거나 NaN 인 항목은 표면형 축으로만 줄 세웁니다.
        """
        want = self._limit_of(limit)
        surface: dict[KnowledgeHitDto, float] = {}
        semantic: dict[KnowledgeHitDto, float] = {}
        for project_id in project_ids:
            (scores,) = await self._knowledge.find_scores(project_id, (query,))
            for score in scores:
                hit = KnowledgeHitDto(project_id, score.reference)
                surface[hit] = score.surface
                if score.semantic is not None and not math.isnan(score.semantic):
                    semantic[hit] = score.semantic
        order = {hit: position for position, hit in enumerate(surface)}
        return fuse_axes((surface, semantic), order)[:want]

    async def search_meeting_records(
        self, query: str, note_ids: Sequence[str], limit: int | None
    ) -> list[MeetingRecordHitDto]:
        """회의록에만 남은 결정·할 일을 노트 범위에서 찾습니다. 두 축 합치기는 지식 검색과 같습니다."""
        want = self._limit_of(limit)
        surface: dict[MeetingRecordHitDto, float] = {}
        semantic: dict[MeetingRecordHitDto, float] = {}
        for score in await self._records.find_scores(note_ids, query):
            hit = MeetingRecordHitDto(score.note_id, score.item_id, score.revision)
            surface[hit] = score.surface
            if score.semantic is not None and not math.isnan(score.semantic):
                semantic[hit] = score.semantic
        order = {hit: position for position, hit in enumerate(surface)}
        return fuse_axes((surface, semantic), order)[:want]

    def _limit_of(self, limit: int | None) -> int:
        if limit is None:
            return self._policy.default_limit
        if limit > self._policy.max_limit:
            raise SearchLimitError(f"결과 수 {limit} 가 상한 {self._policy.max_limit} 을 넘습니다")
        return limit
