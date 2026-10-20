"""저장된 회의 검토 요약을 읽습니다. 원문 전사는 이 응답에 없습니다."""

from typing import Literal

from pydantic import Field

from heymoa.application.dto.notes import NoteSummaryDto
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = ["NoteReviewSummaryBody"]


class _TextBody(ServerBody):
    text: str


class _AgendaBody(ServerBody):
    title: str
    summary: str | None
    description: list[_TextBody]
    sentences: list[_TextBody] = Field(default_factory=list)
    conclusions: list[_TextBody]
    open_items: list[_TextBody]

    def to_lines(self) -> list[str]:
        return [
            f"### {self.title}",
            *([self.summary] if self.summary else []),
            *(each.text for each in self.description or self.sentences),
            *(f"결론: {each.text}" for each in self.conclusions),
            *(f"남은 일: {each.text}" for each in self.open_items),
        ]


class NoteReviewSummaryBody(ServerBody):
    status: Literal["SUCCEEDED", "FAILED", "NOT_AVAILABLE"]
    headline: _TextBody | None
    lead: list[_TextBody]
    agendas: list[_AgendaBody]

    def to_summary(self) -> NoteSummaryDto:
        lines = [self.headline.text] if self.headline is not None else []
        lines.extend(each.text for each in self.lead)
        lines.extend(line for agenda in self.agendas for line in agenda.to_lines())
        return NoteSummaryDto(overview="\n".join(lines))
