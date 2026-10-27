"""대상별 검색. server 가 외부 에이전트 대신 부르고, 받은 범위 안에서만 찾습니다.

처음부터 토큰을 요구합니다. 인증 없는 검색 경로를 한 번도 열지 않습니다.
"""

from typing import Any

from fastapi import Depends

from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import InternalSearchDep, require_internal_token
from heymoa.presentation.schemas.errors import ErrorResponse
from heymoa.presentation.schemas.search import (
    AgendaSearchResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    MeetingRecordSearchResponse,
    NoteScopedSearchRequest,
    ProposalSearchResponse,
    TranscriptSearchResponse,
)

__all__ = ["router"]

router = internal_router(tags=["Searches"], dependencies=[Depends(require_internal_token)])

REFUSED: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "범위가 비었거나 limit 이 상한을 넘음"},
    401: {"model": ErrorResponse, "description": "토큰이 없거나 틀림"},
    424: {
        "model": ErrorResponse,
        "description": "이 대상의 검색을 지금 쓸 수 없음(`SEARCH_UNAVAILABLE`)",
    },
}


@router.post(
    "/transcripts/search",
    operation_id="searchTranscripts",
    summary="노트 범위 안의 전사 검색 (의미·키워드 하이브리드)",
    responses=REFUSED,
)
async def search_transcripts(
    payload: NoteScopedSearchRequest, search: InternalSearchDep
) -> TranscriptSearchResponse:
    hits = await search.search_transcripts(payload.query, payload.note_ids, payload.limit)
    return TranscriptSearchResponse.from_hits(hits)


@router.post(
    "/proposals/search",
    operation_id="searchProposals",
    summary="노트 범위 안의 명제 검색",
    responses=REFUSED,
)
async def search_proposals(
    payload: NoteScopedSearchRequest, search: InternalSearchDep
) -> ProposalSearchResponse:
    found = await search.search_proposals(payload.query, payload.note_ids, payload.limit)
    return ProposalSearchResponse.from_found(found)


@router.post(
    "/agendas/search",
    operation_id="searchAgendas",
    summary="노트 범위 안의 안건 검색",
    responses=REFUSED,
)
async def search_agendas(
    payload: NoteScopedSearchRequest, search: InternalSearchDep
) -> AgendaSearchResponse:
    found = await search.search_agendas(payload.query, payload.note_ids, payload.limit)
    return AgendaSearchResponse.from_found(found)


@router.post(
    "/knowledge/search",
    operation_id="searchKnowledge",
    summary="프로젝트 범위 안의 승인된 지식 검색 (표면형·의미 순위 합치기)",
    responses=REFUSED,
)
async def search_knowledge(
    payload: KnowledgeSearchRequest, search: InternalSearchDep
) -> KnowledgeSearchResponse:
    hits = await search.search_knowledge(payload.query, payload.to_project_ids(), payload.limit)
    return KnowledgeSearchResponse.from_hits(hits)


@router.post(
    "/meeting-records/search",
    operation_id="searchMeetingRecords",
    summary="노트 범위 안의 회의록 전용 항목 검색 (표면형·의미 순위 합치기)",
    responses=REFUSED,
)
async def search_meeting_records(
    payload: NoteScopedSearchRequest, search: InternalSearchDep
) -> MeetingRecordSearchResponse:
    hits = await search.search_meeting_records(payload.query, payload.note_ids, payload.limit)
    return MeetingRecordSearchResponse.from_hits(hits)
