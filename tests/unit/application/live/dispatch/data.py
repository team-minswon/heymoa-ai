# ruff: noqa: F401
import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from tests.doubles.live_context import (
    FakeApplyRequestWriter,
    FakeContextClassifier,
    FakeLiveProgresses,
    FakeLiveRuns,
    FakeLiveSource,
)
from tests.factories.policies import LANE

from heymoa.application.dto.live import (
    ClassificationResultDto,
    LiveSnapshotDto,
    ModelInputDto,
    UtteranceDto,
)
from heymoa.application.dto.live.dispatch import (
    ApplyResultDto,
    AttemptDto,
    LiveProgressDto,
    MeetingDiscoveryDto,
)
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.domain.value_objects.live_dispatch import (
    ApplyStatus,
    AttemptStatus,
    LaneStatus,
)

NOW = datetime(2026, 8, 22, 1, 0, tzinfo=UTC)
NOTE = parse_tsid("0K9GVJT2C4Q2A")
RUN = parse_tsid("0K9GVJT2C4Q2B")
RUN_2 = parse_tsid("0K9GVJT2C4Q2E")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
PAYLOAD = b'{"runKey":"0K9GVJT2C4Q2B"}'
FULL_LINE = "가" * LANE.gate.token_threshold
"""한 줄로 토큰 게이트를 채우는 발화입니다. 게이트 값이 바뀌어도 한 줄 배치가 섭니다."""


class _Tokenizer(TokenCodec):
    @property
    def version(self) -> str:
        return "test-v1"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        return text[-limit:], max(0, len(text) - limit)


class _Clock:
    """정해진 시각을 차례로 내고, 다 쓰면 마지막 값을 되풀이합니다."""

    def __init__(self, *values: datetime) -> None:
        self._values = list(values)

    def __call__(self) -> datetime:
        if len(self._values) > 1:
            return self._values.pop(0)
        return self._values[0]


class _Monotonic:
    def __init__(self, *values: float) -> None:
        self._values = iter(values)

    def __call__(self) -> float:
        return next(self._values)


class _RunKeys:
    def __init__(self, *values: Tsid) -> None:
        self._values = iter(values)
        self.calls = 0

    def __call__(self) -> Tsid:
        self.calls += 1
        return next(self._values)


def _discovery() -> MeetingDiscoveryDto:
    return MeetingDiscoveryDto(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)


def _page() -> SegmentPageDto:
    segment = CommittedSegmentDto(SEGMENT, 1, FULL_LINE, NOW)
    return SegmentPageDto(NOTE, meeting_ended=False, boundary_sequence=None, segments=(segment,))


def _page_for(note_id: Tsid) -> SegmentPageDto:
    """같은 판을 다른 회의로 씁니다. 동시 처리를 재는 테스트에만 필요합니다."""
    segment = CommittedSegmentDto(SEGMENT, 1, FULL_LINE, NOW)
    return SegmentPageDto(note_id, meeting_ended=False, boundary_sequence=None, segments=(segment,))


def _snapshot_for(note_id: Tsid) -> LiveSnapshotDto:
    return _snapshot(note_id=note_id)


def _snapshot(
    from_sequence: int = 1,
    to_sequence: int = 1,
    *,
    note_id: Tsid = NOTE,
    ended: bool = False,
    max_sequence: int | None = None,
    text: str = FULL_LINE,
) -> LiveSnapshotDto:
    """구간에 맞는 발화를 채운 스냅샷입니다. 불변식이 배치와 범위의 일치를 요구합니다."""
    top = max_sequence if max_sequence is not None else to_sequence
    return LiveSnapshotDto(
        note_id=note_id,
        meeting_ended=ended,
        max_sequence=top,
        boundary_sequence=top if ended else None,
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        context_from_sequence=None,
        window=(),
        batch=tuple(
            UtteranceDto(SEGMENT, sequence, text, None)
            for sequence in range(from_sequence, to_sequence + 1)
        ),
        proposals=(),
    )


def _result() -> ClassificationResultDto:
    return ClassificationResultDto(
        model_input=ModelInputDto((), (), ()),
        changes=(),
        drops=(),
        raw_delta_count=0,
        semantic_unit_count=0,
        raw_delta_saturated=False,
        semantic_unit_saturated=False,
        model_version="model-v1",
        prompt_version="prompt-v1",
        tokenizer_version="test-v1",
        shortlist_version="v1",
    )


def _attempt(*, delivery_count: int = 1) -> AttemptDto:
    """열린 채 남은 시도입니다. 프로세스가 도중에 죽은 자리를 흉내 냅니다."""
    return AttemptDto(RUN, NOTE, 1, 1, delivery_count=delivery_count)


__all__ = [
    "FULL_LINE",
    "asyncio",
    "Sequence",
    "replace",
    "datetime",
    "pytest",
    "ClassificationResultDto",
    "LiveSnapshotDto",
    "UtteranceDto",
    "ApplyResultDto",
    "AttemptDto",
    "LiveProgressDto",
    "MeetingDiscoveryDto",
    "SegmentPageDto",
    "CommittedSegmentDto",
    "Tsid",
    "parse_tsid",
    "LiveAuthError",
    "LiveContractError",
    "LiveRetryableError",
    "LiveSnapshotStoppedError",
    "LiveUnknownApplyResultError",
    "ApplyRequestWriter",
    "LiveDispatchService",
    "ApplyStatus",
    "AttemptStatus",
    "LaneStatus",
    "FakeApplyRequestWriter",
    "FakeContextClassifier",
    "FakeLiveProgresses",
    "FakeLiveRuns",
    "FakeLiveSource",
    "NOW",
    "NOTE",
    "RUN",
    "RUN_2",
    "SEGMENT",
    "PAYLOAD",
    "_Tokenizer",
    "_Clock",
    "_Monotonic",
    "_RunKeys",
    "_discovery",
    "_page",
    "_page_for",
    "_snapshot",
    "_snapshot_for",
    "_result",
    "_attempt",
]
