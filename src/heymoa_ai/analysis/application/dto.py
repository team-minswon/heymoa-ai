"""큐에 실리는 작업 단위. 워커로 옮길 때 그대로 직렬화해야 해서 pydantic을 씁니다."""

from pydantic import BaseModel, ConfigDict

from heymoa_ai.analysis.domain.entities import Transcript, TranscriptSegment

__all__ = ["AnalysisJob", "JobSegment"]


class JobSegment(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


class AnalysisJob(BaseModel):
    model_config = ConfigDict(frozen=True)

    analysis_id: str
    note_id: str
    callback_url: str
    language: str | None = None
    participants: tuple[str, ...] = ()
    segments: tuple[JobSegment, ...]

    def to_transcript(self) -> Transcript:
        return Transcript(
            segments=tuple(
                TranscriptSegment(
                    text=s.text, start_ms=s.start_ms, end_ms=s.end_ms, speaker=s.speaker
                )
                for s in self.segments
            ),
            language=self.language,
            participants=self.participants,
        )
