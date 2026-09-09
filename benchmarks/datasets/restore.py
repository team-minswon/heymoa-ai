"""데이터셋을 제품 DTO 로 되돌립니다.

**식별자를 결정적으로 만듭니다.** `new_tsid()` 는 시각 기반이라 실험마다 다른 값이 나오고,
그러면 같은 입력으로 두 번 돌린 기록이 바이트로 안 같습니다. 세션 id 와 발화 번호를 섞은
해시를 쓰므로 같은 데이터셋은 언제 읽어도 같은 id 를 냅니다.
"""

import hashlib

from benchmarks.datasets.loading import SpokenLine, TranscriptSession
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.entities.transcript import Transcript
from heymoa.domain.value_objects.transcript_segment import TranscriptSegment

__all__ = ["segment_id_of", "to_transcript"]

_TSID_BITS = 62
"""TSID 가 담는 정수의 폭입니다. 넘기면 canonical 표기가 13자를 벗어납니다."""


def segment_id_of(session_id: str, sequence: int) -> Tsid:
    """세션과 발화 번호로 정해지는 식별자입니다."""
    digest = hashlib.sha256(f"{session_id}#{sequence}".encode()).digest()
    return Tsid(int.from_bytes(digest[:8], "big") % (1 << _TSID_BITS))


def to_transcript(session: TranscriptSession, *, language: str | None = "ko") -> Transcript:
    """전사 세션을 분석이 받는 모양으로 바꿉니다.

    발화의 확정 시각을 끝 시각으로 두고 시작은 앞 발화의 끝으로 잡습니다. 데이터셋이 구간을
    안 들고 있어서 겹치지 않는 순서만 만들어 주는 것이고, 지속 시간을 재는 데 쓰지 않습니다.
    """
    segments: list[TranscriptSegment] = []
    start = 0
    for line in sorted(session.utterances, key=lambda item: item.sequence):
        end = max(line.finalized_after_ms, start)
        segments.append(
            TranscriptSegment(
                segment_id=segment_id_of(session.session_id, line.sequence),
                text=line.text,
                start_ms=start,
                end_ms=end,
                speaker=line.speaker,
            )
        )
        start = end
    return Transcript(
        segments=tuple(segments),
        language=language,
        participants=session.participants,
        speaker_state=session.speaker_state,
    )


def spoken_lines_of(session: TranscriptSession) -> tuple[SpokenLine, ...]:
    """발화를 번호 순으로 돌려줍니다. 목 서버가 스냅숏을 만들 때 씁니다."""
    return tuple(sorted(session.utterances, key=lambda item: item.sequence))
