from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live_dispatch import CommittedSegment, SegmentPage
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.domain.value_objects.live_dispatch import BatchGate

__all__ = ["BatchSelection", "select_batch"]

_TOKEN_THRESHOLD = 150
_TIME_THRESHOLD = timedelta(seconds=15)


@dataclass(frozen=True, slots=True)
class BatchSelection:
    segments: tuple[CommittedSegment, ...]
    gate: BatchGate


def select_batch(
    page: SegmentPage,
    *,
    now: datetime,
    tokenizer: TokenCodec,
    token_threshold: int = _TOKEN_THRESHOLD,
    time_threshold: timedelta = _TIME_THRESHOLD,
) -> BatchSelection | None:
    _validate_page(page)
    if not page.segments:
        return None
    prefix = _token_prefix(page.segments, tokenizer, token_threshold)
    if prefix is not None:
        return BatchSelection(prefix, BatchGate.TOKEN)
    if page.meeting_ended:
        if page.segments[-1].sequence == page.boundary_sequence:
            return BatchSelection(page.segments, BatchGate.BOUNDARY)
        return BatchSelection(page.segments, BatchGate.BACKLOG_PAGE)
    if now - page.segments[0].finalized_at >= time_threshold:
        return BatchSelection(page.segments, BatchGate.TIME)
    return None


def _validate_page(page: SegmentPage) -> None:
    if page.meeting_ended != (page.boundary_sequence is not None):
        raise ValueError("회의 종료 상태와 경계가 일치하지 않습니다")
    if page.boundary_sequence is not None and page.boundary_sequence < 0:
        raise ValueError("종료 경계는 음수일 수 없습니다")
    sequences = tuple(segment.sequence for segment in page.segments)
    if sequences and sequences != tuple(range(sequences[0], sequences[-1] + 1)):
        raise ValueError("segment sequence는 연속이어야 합니다")
    if page.boundary_sequence is not None and sequences and sequences[-1] > page.boundary_sequence:
        raise ValueError("segment sequence가 종료 경계를 넘었습니다")


def _token_prefix(
    segments: tuple[CommittedSegment, ...], tokenizer: TokenCodec, threshold: int
) -> tuple[CommittedSegment, ...] | None:
    if threshold < 1:
        raise ValueError("token threshold는 양수여야 합니다")
    total = 0
    for index, segment in enumerate(segments, start=1):
        total += tokenizer.size_of(segment.text)
        if total >= threshold:
            return segments[:index]
    return None
