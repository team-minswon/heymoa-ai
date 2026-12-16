from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.runtime import BatchGatePolicy
from heymoa.domain.value_objects.live_batching import BatchGate

__all__ = ["BatchSelection", "BatchThresholds", "WaitingTail", "select_batch"]

_MAX_LINES = 40
"""batch 줄 수의 상한입니다. 출력 스키마의 `line` enum 상한과 같아야 합니다."""


@dataclass(frozen=True, slots=True)
class BatchSelection:
    segments: tuple[CommittedSegmentDto, ...]
    gate: BatchGate


@dataclass(frozen=True, slots=True)
class WaitingTail:
    """`select_batch` 가 묶지 않은 꼬리입니다. 같은 구간이면 `ready_at` 전까지 기다립니다."""

    watermark: int
    max_sequence: int
    ready_at: datetime

    @classmethod
    def after(
        cls,
        page: SegmentPageDto,
        watermark: int,
        max_sequence: int,
        time_threshold: timedelta,
        quiet: timedelta | None = None,
    ) -> "WaitingTail":
        ready_at = page.segments[0].finalized_at + time_threshold
        if quiet is not None:
            ready_at = min(ready_at, page.segments[-1].finalized_at + quiet)
        return cls(watermark, max_sequence, ready_at)

    def is_waiting(self, watermark: int, max_sequence: int, now: datetime) -> bool:
        return (watermark, max_sequence) == (self.watermark, self.max_sequence) and (
            now < self.ready_at
        )


@dataclass(frozen=True, slots=True)
class BatchThresholds:
    """배치 게이트 정책을 시간 값으로 바꿔 듭니다."""

    token_threshold: int
    time_threshold: timedelta
    quiet: timedelta | None

    @classmethod
    def from_policy(cls, gate: BatchGatePolicy) -> "BatchThresholds":
        return cls(
            gate.token_threshold,
            timedelta(seconds=gate.time_threshold_seconds),
            None if gate.quiet_seconds is None else timedelta(seconds=gate.quiet_seconds),
        )

    def select(
        self, page: SegmentPageDto, now: datetime, tokenizer: TokenCodec
    ) -> "BatchSelection | None":
        """이 문턱으로 `select_batch` 를 부릅니다."""
        return select_batch(
            page,
            now=now,
            tokenizer=tokenizer,
            token_threshold=self.token_threshold,
            time_threshold=self.time_threshold,
            quiet=self.quiet,
        )

    def waiting_tail(self, page: SegmentPageDto, watermark: int, max_sequence: int) -> WaitingTail:
        """이 문턱으로 묶지 않은 꼬리를 만듭니다."""
        return WaitingTail.after(page, watermark, max_sequence, self.time_threshold, self.quiet)


def select_batch(
    page: SegmentPageDto,
    *,
    now: datetime,
    tokenizer: TokenCodec,
    token_threshold: int,
    time_threshold: timedelta,
    quiet: timedelta | None = None,
    max_lines: int = _MAX_LINES,
) -> BatchSelection | None:
    """이번 batch 로 묶을 전사 조각을 고릅니다.

    Args:
        page: 계약 검증(`validate_page`)을 지난 전사 페이지입니다.
        quiet: 발화가 이만큼 끊기면 시간 상한을 기다리지 않고 묶습니다. None 이면 끕니다.
        max_lines: batch 줄 수의 상한입니다.

    Returns:
        묶을 조건이 아직 차지 않았으면 None 입니다.
    """
    if not page.segments:
        return None
    selected = _fired_batch(
        page,
        now=now,
        tokenizer=tokenizer,
        token_threshold=token_threshold,
        time_threshold=time_threshold,
        quiet=quiet,
    )
    return None if selected is None else _cap_lines(selected, max_lines)


def _fired_batch(
    page: SegmentPageDto,
    *,
    now: datetime,
    tokenizer: TokenCodec,
    token_threshold: int,
    time_threshold: timedelta,
    quiet: timedelta | None,
) -> BatchSelection | None:
    """batch 를 터뜨린 조건을 찾습니다. 크기는 보지 않습니다."""
    prefix = _token_prefix(page.segments, tokenizer, token_threshold)
    if prefix is not None:
        return BatchSelection(prefix, BatchGate.TOKEN)
    if page.meeting_ended:
        if page.segments[-1].sequence == page.boundary_sequence:
            return BatchSelection(page.segments, BatchGate.BOUNDARY)
        return BatchSelection(page.segments, BatchGate.BACKLOG_PAGE)
    if now - page.segments[0].finalized_at >= time_threshold:
        return BatchSelection(page.segments, BatchGate.TIME)
    if quiet is not None and now - page.segments[-1].finalized_at >= quiet:
        return BatchSelection(page.segments, BatchGate.QUIET)
    return None


def _cap_lines(selection: BatchSelection, max_lines: int) -> BatchSelection:
    """줄 수가 상한을 넘으면 앞에서 자릅니다. 자른 `BOUNDARY` batch 는 `BACKLOG_PAGE` 가 됩니다.

    Raises:
        ValueError: `max_lines` 가 1 보다 작을 때입니다.
    """
    if max_lines < 1:
        raise ValueError("batch 줄 천장은 양수여야 합니다")
    if len(selection.segments) <= max_lines:
        return selection
    gate = BatchGate.BACKLOG_PAGE if selection.gate is BatchGate.BOUNDARY else selection.gate
    return BatchSelection(selection.segments[:max_lines], gate)


def _token_prefix(
    segments: tuple[CommittedSegmentDto, ...], tokenizer: TokenCodec, threshold: int
) -> tuple[CommittedSegmentDto, ...] | None:
    if threshold < 1:
        raise ValueError("token threshold는 양수여야 합니다")
    total = 0
    for index, segment in enumerate(segments, start=1):
        total += tokenizer.size_of(segment.text)
        if total >= threshold:
            return segments[:index]
    return None
