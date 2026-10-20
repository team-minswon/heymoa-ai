"""원본 명제의 후보 판과 해당 후보 묶음의 검사 위치입니다."""

from typing import Annotated, Self

from pydantic import Field, StrictBool, model_validator

from heymoa.domain.value_objects.proposal import CloseReason
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.context import FeedRevisionBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeTsid


class _ProposalBody(FeedRevisionBody):
    proposal_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1)]
    close_reason: CloseReason | None


class ProposalCandidatesBody(ServerBody):
    proposals: list[_ProposalBody]
    next_candidate_index: Annotated[int, Field(strict=True, ge=0)] | None
    examined_through_candidate_index: Annotated[int, Field(strict=True, ge=0)]
    batch_exhausted: StrictBool

    @model_validator(mode="after")
    def _position(self) -> Self:
        if self.batch_exhausted != (self.next_candidate_index is None):
            raise ValueError("후보 묶음의 소진 여부와 다음 위치가 다릅니다")
        return self
