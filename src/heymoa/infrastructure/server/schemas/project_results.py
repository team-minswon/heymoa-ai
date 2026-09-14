from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from heymoa.application.dto.project_analysis.summary import SummarySection
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = [
    "ApprovedReferenceBody",
    "ProjectSummaryBody",
]


class _ProjectValueBody(ServerBody):
    model_config = ConfigDict(extra="forbid")


class ApprovedReferenceBody(_ProjectValueBody):
    type: Literal["APPROVED"]
    item_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]


class _DescriptionSourceBody(_ProjectValueBody):
    type: Literal["DESCRIPTION"]
    revision: Annotated[int, Field(strict=True, ge=0)]


class _ApprovedSourceBody(_ProjectValueBody):
    type: Literal["APPROVED"]
    item: ApprovedReferenceBody
    evidence: list[TsidWire] = Field(min_length=1)


class _SummaryStatementBody(_ProjectValueBody):
    section: SummarySection
    title: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    sources: list[_DescriptionSourceBody | _ApprovedSourceBody] = Field(min_length=1)


class ProjectSummaryBody(_ProjectValueBody):
    statements: list[_SummaryStatementBody]
    criteria: str = Field(min_length=1)
    unavailable_reason: str | None
