"""대상별 검색 경로의 wire 모양입니다. 이름은 계약 제안(spec APP-1367 `docs/openapi.yaml`)의 스키마와 같습니다."""

from typing import Annotated, Self

from pydantic import AfterValidator, Field, StringConstraints

from heymoa.application.identifiers.tsid import (
    CANONICAL_TSID,
    Tsid,
    parse_tsid,
    validate_tsid_wire,
)
from heymoa.application.interfaces.agendas import FoundAgendaDto
from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.application.services.internal_search_service import (
    KnowledgeHitDto,
    MeetingRecordHitDto,
)
from heymoa.domain.value_objects.search import SearchHitVo
from heymoa.presentation.schemas.base import Revision, Wire

__all__ = [
    "AgendaSearchResponse",
    "KnowledgeSearchRequest",
    "KnowledgeSearchResponse",
    "MeetingRecordSearchResponse",
    "NoteScopedSearchRequest",
    "ProposalSearchResponse",
    "TranscriptSearchResponse",
]

type _Query = Annotated[str, StringConstraints(min_length=1)]
type _Limit = Annotated[int | None, Field(ge=1)]
"""상한은 정책 값이라 여기서 막지 않습니다. 유스케이스가 400 으로 거절합니다."""
type _Rank = Annotated[int, Field(ge=1)]
type _ProjectId = Annotated[str, Field(pattern=CANONICAL_TSID), AfterValidator(validate_tsid_wire)]


class NoteScopedSearchRequest(Wire):
    query: _Query
    note_ids: Annotated[list[str], Field(min_length=1)]
    """이 노트들 안에서만 찾습니다. 넓히지 않습니다."""
    limit: _Limit = None


class KnowledgeSearchRequest(Wire):
    query: _Query
    project_ids: Annotated[list[_ProjectId], Field(min_length=1)]
    limit: _Limit = None

    def to_project_ids(self) -> list[Tsid]:
        return [parse_tsid(project_id) for project_id in self.project_ids]


class TranscriptSearchItem(Wire):
    rank: _Rank
    note_id: str
    start_ms: Annotated[int, Field(ge=0)]
    text: str
    """ai 가 색인한 전사 조각입니다. server 가 같은 조각을 되찾을 수 없어 본문을 싣습니다."""


class TranscriptSearchResponse(Wire):
    items: list[TranscriptSearchItem]

    @classmethod
    def from_hits(cls, hits: list[SearchHitVo]) -> Self:
        return cls(
            items=[
                TranscriptSearchItem(
                    rank=rank, note_id=hit.note_id, start_ms=hit.start_ms, text=hit.text
                )
                for rank, hit in enumerate(hits, start=1)
            ]
        )


class ProposalSearchItem(Wire):
    rank: _Rank
    note_id: str
    proposal_id: str
    revision: Revision


class ProposalSearchResponse(Wire):
    items: list[ProposalSearchItem]

    @classmethod
    def from_found(cls, found: list[FoundProposalDto]) -> Self:
        return cls(
            items=[
                ProposalSearchItem(
                    rank=rank,
                    note_id=item.note_id,
                    proposal_id=item.proposal_id,
                    revision=item.revision,
                )
                for rank, item in enumerate(found, start=1)
            ]
        )


class AgendaSearchItem(Wire):
    rank: _Rank
    note_id: str
    agenda_id: str


class AgendaSearchResponse(Wire):
    items: list[AgendaSearchItem]

    @classmethod
    def from_found(cls, found: list[FoundAgendaDto]) -> Self:
        return cls(
            items=[
                AgendaSearchItem(rank=rank, note_id=item.note_id, agenda_id=item.agenda_id)
                for rank, item in enumerate(found, start=1)
            ]
        )


class KnowledgeSearchItem(Wire):
    rank: _Rank
    project_id: str
    item_id: str
    revision: Revision


class KnowledgeSearchResponse(Wire):
    items: list[KnowledgeSearchItem]

    @classmethod
    def from_hits(cls, hits: list[KnowledgeHitDto]) -> Self:
        return cls(
            items=[
                KnowledgeSearchItem(
                    rank=rank,
                    project_id=str(hit.project_id),
                    item_id=str(hit.reference.id),
                    revision=hit.reference.revision,
                )
                for rank, hit in enumerate(hits, start=1)
            ]
        )


class MeetingRecordSearchItem(Wire):
    rank: _Rank
    note_id: str
    item_id: str
    """승인한 검토본의 회의록 전용 항목(프로젝트에 반영하지 않은 결정·할 일)입니다."""
    revision: Revision


class MeetingRecordSearchResponse(Wire):
    items: list[MeetingRecordSearchItem]

    @classmethod
    def from_hits(cls, hits: list[MeetingRecordHitDto]) -> Self:
        return cls(
            items=[
                MeetingRecordSearchItem(
                    rank=rank,
                    note_id=str(hit.note_id),
                    item_id=str(hit.item_id),
                    revision=hit.revision,
                )
                for rank, hit in enumerate(hits, start=1)
            ]
        )
