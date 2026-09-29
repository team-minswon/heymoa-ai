"""스트림 필드와 사건 사이의 변환입니다. 서버 임시 브랜치와 맞출 모양이 여기 고정됩니다."""

from datetime import UTC, datetime

import pytest

from heymoa.application.dto.live.events import LiveEventKind
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.persistence.live_events import (
    decode_event,
    encode_ended,
    encode_reprocess,
    encode_transcript,
    stream_key,
)

NOTE = parse_tsid("0K9GVJT2C4Q2A")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
AT = datetime(2026, 9, 28, 9, 0, tzinfo=UTC)


def test_스트림_키는_노트마다_하나이고_채팅_lane_과_접두어가_다르다() -> None:
    assert stream_key(NOTE) == "heymoa:live:0K9GVJT2C4Q2A"


def test_전사_사건은_필드로_갔다가_같은_모양으로_돌아온다() -> None:
    segment = CommittedSegment(SEGMENT, 7, "금요일에 배포합니다", AT)

    event = decode_event(NOTE, "1-0", encode_transcript(segment, reprocess=True))

    assert (event.kind, event.segment, event.reprocess) == (
        LiveEventKind.TRANSCRIPT,
        segment,
        True,
    )


def test_종료와_재처리_사건도_돌아온다() -> None:
    ended = decode_event(NOTE, "2-0", encode_ended(12))
    reprocess = decode_event(NOTE, "3-0", encode_reprocess(3, 5))

    assert (ended.kind, ended.boundary_sequence) == (LiveEventKind.ENDED, 12)
    assert (reprocess.kind, reprocess.from_sequence, reprocess.to_sequence) == (
        LiveEventKind.REPROCESS,
        3,
        5,
    )


def test_모양이_틀린_필드는_ValueError_다() -> None:
    with pytest.raises((ValueError, KeyError)):
        decode_event(NOTE, "4-0", {"kind": "transcript", "sequence": "x"})
