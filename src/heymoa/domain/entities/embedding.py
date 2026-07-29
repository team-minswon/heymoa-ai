from dataclasses import dataclass

__all__ = ["EmbeddedChunk", "SearchHit", "TranscriptChunk"]


@dataclass(frozen=True, slots=True)
class TranscriptChunk:
    index: int
    text: str
    start_ms: int
    """청크 첫 발화의 시각입니다. "언제 나온 얘기인가"를 답하는 값입니다."""


@dataclass(frozen=True, slots=True)
class EmbeddedChunk:
    chunk: TranscriptChunk
    vector: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class SearchHit:
    note_id: str
    text: str
    start_ms: int
