"""server → 우리 요청의 wire 포맷. analysisId·noteId는 13자 TSID 문자열이다."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment

__all__ = ["AnalysisAcceptedResponse", "CreateAnalysisRequest", "TranscriptSegmentIn"]


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TranscriptSegmentIn(_Wire):
    text: str
    startMs: int = Field(ge=0)  # noqa: N815 — 계약이 camelCase다
    endMs: int = Field(ge=0)  # noqa: N815
    speaker: str | None = None

    @field_validator("text")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        """공백만 있는 세그먼트는 전사가 아니다. LLM까지 보내면 비용만 든다."""
        if not value.strip():
            raise ValueError("빈 세그먼트")
        return value

    @model_validator(mode="after")
    def _check_span(self) -> "TranscriptSegmentIn":
        """끝이 시작보다 앞이면 전사가 깨진 것이다. 각각 0 이상인지만 봐서는 못 잡는다."""
        if self.endMs < self.startMs:
            raise ValueError(f"endMs({self.endMs})가 startMs({self.startMs})보다 앞이다")
        return self


class CreateAnalysisRequest(_Wire):
    analysisId: str  # noqa: N815
    noteId: str  # noqa: N815
    callbackUrl: str  # noqa: N815
    language: str | None = None
    participants: list[str] = Field(default_factory=list)
    segments: list[TranscriptSegmentIn] = Field(min_length=1)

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
