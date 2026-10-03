from dataclasses import dataclass
from datetime import datetime, timedelta

from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.domain.value_objects.live_batching import BatchGate

__all__ = ["BatchSelection", "WaitingTail", "select_batch"]

_MAX_LINES = 40
"""batch 줄 수의 천장입니다. 출력 스키마의 `line` enum 상한과 같아야 합니다.

넘겨 보내면 41번째부터는 모델이 근거로 가리킬 문법이 없어서, 거기서 나온 명제는
근거 없이 버려지거나 엉뚱한 줄에 붙습니다. 평시에는 안 걸리고, 1토큰짜리 발화가
쏟아지거나 backlog 를 몰아 볼 때 걸립니다.
"""


@dataclass(frozen=True, slots=True)
class BatchSelection:
    segments: tuple[CommittedSegmentDto, ...]
    gate: BatchGate


@dataclass(frozen=True, slots=True)
class WaitingTail:
    """`select_batch` 가 묶지 않은 꼬리입니다. 같은 구간을 다시 읽어도 답이 안 바뀌는 동안 기다립니다.

    토큰 조건은 새 전사가 와야(`max_sequence` 가 올라야) 차고, 시간 조건은 시계만 봅니다.
    그래서 구간이 같으면 `ready_at` 전까지는 읽어도 묶이지 않습니다.
    """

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
    """무엇을 이번 batch 로 묶을지입니다. `page` 는 계약 검증(`validate_page`)을 지난 것입니다.

    문턱은 부르는 쪽이 줍니다. 여기에 기본값을 두면 manifest 의 `live` 절과 정본이
    둘이 되어, 운영이 manifest 를 고쳐도 안 바뀌는 경로가 생깁니다.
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
    """무엇이 batch 를 터뜨렸는가. 크기는 안 봅니다."""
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
    """천장을 넘으면 앞에서 자릅니다. 남은 것은 다음 cycle 이 봅니다.

    자른 batch 는 더 이상 종료 경계에서 끝나지 않습니다. 그래서 `BOUNDARY` 는
    `BACKLOG_PAGE` 가 됩니다 — 나머지 gate 는 왜 터졌는지를 말하므로 그대로 둡니다.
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
