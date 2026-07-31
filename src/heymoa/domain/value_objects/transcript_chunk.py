from dataclasses import dataclass

__all__ = ["TranscriptChunk"]


@dataclass(frozen=True, slots=True)
class TranscriptChunk:
    """전사를 찾아볼 수 있는 단위로 자른 한 조각입니다."""

    index: int
    text: str
    start_ms: int

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("조각 번호가 음수입니다")
        if not self.text.strip():
            raise ValueError("빈 조각은 만들 수 없습니다")
        if self.start_ms < 0:
            raise ValueError("시각이 음수입니다")
