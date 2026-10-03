from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictStr, model_validator

from heymoa.application.dto.knowledge_summary import (
    KnowledgeStatementDto,
    KnowledgeSummaryDto,
    KnowledgeSummaryGenerationDto,
    KnowledgeSummaryResultDto,
    KnowledgeSummaryStatus,
)
from heymoa.application.dto.project_analysis.summary import ApprovedSourceDto, DescriptionSourceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    KnowledgeReferenceBody,
    KnowledgeTsid,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

type _Revision = Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]


class _SourceBody(ServerBody):
    type: Literal["DESCRIPTION", "APPROVED"]
    revision: _Revision | None
    item: KnowledgeReferenceBody | None
    evidence: list[KnowledgeTsid]

    def to_source(self) -> DescriptionSourceDto | ApprovedSourceDto:
        if self.type == "DESCRIPTION":
            if self.revision is None or self.item is not None or self.evidence:
                raise ValueError("설명 출처의 판과 승인 출처가 섞였습니다")
            return DescriptionSourceDto(self.revision)
        if self.item is None or self.revision is not None:
            raise ValueError("승인 출처의 항목과 설명 판이 섞였습니다")
        return ApprovedSourceDto(self.item.to_value(), tuple(parse_tsid(x) for x in self.evidence))


class _StatementBody(ServerBody):
    section: StrictStr
    title: StrictStr
    explanation: StrictStr
    sources: list[_SourceBody]

    def to_statement(self) -> KnowledgeStatementDto:
        return KnowledgeStatementDto(
            self.section,
            self.title,
            self.explanation,
            tuple(source.to_source() for source in self.sources),
        )


class _SummaryBody(ServerBody):
    criteria: StrictStr
    statements: list[_StatementBody]
    unavailable_reason: None


class _GenerationBody(ServerBody):
    request_id: KnowledgeTsid
    description_revision: _Revision
    approval_version: _Revision
    error_code: StrictStr | None
    unavailable_reason: StrictStr | None

    def to_generation(self) -> KnowledgeSummaryGenerationDto:
        return KnowledgeSummaryGenerationDto(
            parse_tsid(self.request_id),
            self.description_revision,
            self.approval_version,
            self.error_code,
            self.unavailable_reason,
        )


class _ResultBody(ServerBody):
    request_id: KnowledgeTsid
    run_id: KnowledgeTsid
    result_version: KnowledgeTsid
    input_version: StrictStr
    description_revision: _Revision
    approval_version: _Revision
    summary: _SummaryBody

    def to_result(self) -> KnowledgeSummaryResultDto:
        return KnowledgeSummaryResultDto(
            parse_tsid(self.request_id),
            parse_tsid(self.run_id),
            parse_tsid(self.result_version),
            self.input_version,
            self.description_revision,
            self.approval_version,
            self.summary.criteria,
            tuple(x.to_statement() for x in self.summary.statements),
        )


class KnowledgeSummaryBody(ServerBody):
    project_id: KnowledgeTsid
    description_revision: _Revision
    approval_version: _Revision
    status: KnowledgeSummaryStatus
    generation: _GenerationBody | None
    result: _ResultBody | None
    stale: StrictBool | None

    @model_validator(mode="after")
    def require_versions(self) -> Self:
        expected = (
            None
            if self.result is None
            else (
                self.description_revision != self.result.description_revision
                or self.approval_version != self.result.approval_version
            )
        )
        if self.stale is not expected:
            raise ValueError("요약의 현재 기준과 성공 기준이 stale과 다릅니다")
        if (self.status == "NOT_REQUESTED") != (self.generation is None):
            raise ValueError("요약 요청 상태와 최신 요청이 다릅니다")
        if self.status == "SUCCEEDED" and self.result is None:
            raise ValueError("성공 요약의 결과가 없습니다")
        return self

    def to_summary(self) -> KnowledgeSummaryDto:
        return KnowledgeSummaryDto(
            parse_tsid(self.project_id),
            self.description_revision,
            self.approval_version,
            self.status,
            self.generation.to_generation() if self.generation else None,
            self.result.to_result() if self.result else None,
            self.stale,
        )
