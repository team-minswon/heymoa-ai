"""server → 우리 요청의 wire 포맷.

계약: `contracts/heymoa-ai.openapi.yml`의 `CreateAnalysisRequest`.
`analysisId`·`noteId`는 13자 TSID 문자열이다 — UUID가 아니다.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment

__all__ = ["AnalysisAcceptedResponse", "CreateAnalysisRequest", "TranscriptSegmentIn"]


class _Wire(BaseModel):
    """계약에 없는 필드가 들어오면 거부한다."""

    model_config = ConfigDict(extra="forbid")


class TranscriptSegmentIn(_Wire):
    text: str
    startMs: int = Field(ge=0)  # noqa: N815 — 계약이 camelCase다
    endMs: int = Field(ge=0)  # noqa: N815
    speaker: str | None = None


class CreateAnalysisRequest(_Wire):
    analysisId: str  # noqa: N815
    noteId: str  # noqa: N815
    callbackUrl: str  # noqa: N815
    language: str | None = None
    participants: list[str] = Field(default_factory=list)
    segments: list[TranscriptSegmentIn]

    def to_job(self) -> AnalysisJob:
        return AnalysisJob(
            analysis_id=self.analysisId,
            note_id=self.noteId,
            callback_url=self.callbackUrl,
            language=self.language,
            participants=tuple(self.participants),
            segments=tuple(
                JobSegment(text=s.text, start_ms=s.startMs, end_ms=s.endMs, speaker=s.speaker)
                for s in self.segments
            ),
        )


class AnalysisAcceptedResponse(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["ACCEPTED"] = "ACCEPTED"
