"""큐에 실리는 작업 단위.

pydantic을 쓴 이유는 나중에 워커로 옮길 때 이 값을 그대로 Redis에 넣어야 해서다.
dataclass로 두면 그때 직렬화 코드를 새로 만들어야 한다.
"""

from pydantic import BaseModel, ConfigDict

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment

__all__ = ["AnalysisJob", "JobSegment"]


class JobSegment(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


class AnalysisJob(BaseModel):
    """analysis_id는 heymoa-server가 발급한 13자 TSID다. 멱등성 키이기도 하다."""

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
