"""전사. 도메인·application·infrastructure·presentation이 같이 씁니다.

**기본값이 곧 "정상적인 것"입니다.** 테스트는 자기가 흔드는 축만 인자로 줍니다.
그래야 무엇을 보는 테스트인지가 인자에 드러납니다.
"""

from tsidpy import TSID

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.entities.transcript import Transcript, TranscriptSegmentVo

__all__ = ["EMPTY", "SPOKEN", "segment", "segment_id", "transcript"]

SPOKEN = "배포 스크립트 고치자"

SEGMENT_MS = 1000
"""한 발화가 차지하는 시각 폭입니다. 겹치지 않게만 두면 됩니다."""


def segment_id(seed: int) -> TSID:
    """읽히는 자리를 남긴 canonical id 입니다. 같은 seed 가 같은 값을 냅니다."""
    return parse_tsid(f"01JSEG{seed:07d}")


def segment(
    text: str = SPOKEN,
    start_ms: int = 0,
    end_ms: int | None = None,
    segment_id_: TSID | None = None,
) -> TranscriptSegmentVo:
    """id를 안 주면 시작 시각으로 만듭니다. 한 전사 안에서는 그것만으로 안 겹칩니다."""
    return TranscriptSegmentVo(
        segment_id=segment_id_ or segment_id(start_ms),
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + SEGMENT_MS if end_ms is None else end_ms,
    )


def transcript(*texts: str, language: str | None = None) -> Transcript:
    """발화를 순서대로 놓습니다. 안 주면 두 줄짜리입니다."""
    lines = texts or (SPOKEN, "네 제가 하겠습니다")
    return Transcript(
        segments=tuple(segment(text, i * SEGMENT_MS) for i, text in enumerate(lines)),
        language=language,
    )


EMPTY = Transcript(segments=())
"""발화가 하나도 없는 전사입니다. 전부 못 쓰는 것과 다릅니다."""
