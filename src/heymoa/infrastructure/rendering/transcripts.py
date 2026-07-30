"""전사 검색 결과를 모델이 읽는 텍스트로 옮깁니다."""

from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.search import SearchHit

__all__ = ["NOTHING_FOUND", "hits", "markdown"]

NOTHING_FOUND = "찾은 것이 없습니다. 다른 말로 다시 찾아보거나 노트를 직접 읽어 보세요."


def hits(found: list[SearchHit]) -> str:
    """`note_id`를 같이 씁니다. 모델이 그 값으로 노트를 통째로 읽을 수 있어야 합니다."""
    if not found:
        return NOTHING_FOUND
    return "\n".join(f"- `{hit.note_id}` [{_stamp(hit.start_ms)}] {hit.text}" for hit in found)


def _stamp(start_ms: int) -> str:
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


def markdown(transcript: Transcript) -> str:
    """분석 모델이 읽는 전사입니다. 화자가 있으면 앞에 답니다.

    검색 결과 렌더(`hits`)와 모양이 다른 이유는 쓰임이 달라서입니다. 저쪽은 "어느
    노트의 몇 분"을 찾게 하는 목록이고, 이쪽은 회의 전체를 읽히게 하는 본문입니다.
    """
    return "\n".join(_line(segment) for segment in transcript.segments if segment.usable)


def _line(segment: TranscriptSegment) -> str:
    return f"{segment.speaker}: {segment.text}" if segment.speaker else segment.text
