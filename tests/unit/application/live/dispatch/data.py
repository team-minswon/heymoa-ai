# ruff: noqa: F401
import asyncio
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from tests.doubles.live_context import (
    FakeApplyRequestWriter,
    FakeContextClassifier,
    FakeLiveProgressRepository,
    FakeLiveRuns,
    FakeLiveSource,
)
from tests.doubles.ports import Running

from heymoa.application.dto.live import ClassificationResult, LiveSnapshot, ModelInput, Utterance
from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    LiveProgress,
    MeetingDiscovery,
    PreparedApply,
    PreparedAttempt,
)
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotRequeryError,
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
COMPLETED = datetime(2026, 8, 22, 1, 0, 1, tzinfo=UTC)
NOTE = parse_tsid("0K9GVJT2C4Q2A")
RUN = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
PAYLOAD = b'{"runKey":"0K9GVJT2C4Q2B"}'
PAYLOAD_HASH = "a" * 64


class _Tokenizer(TokenCodec):
    @property
    def version(self) -> str:
        return "test-v1"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        return text[-limit:], max(0, len(text) - limit)


class _Clock:
    def __init__(self, *values: datetime) -> None:
        self._values = iter(values)

    def __call__(self) -> datetime:
        return next(self._values)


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


class _Deadlines:
    def __init__(self) -> None:
        self.calls: list[float] = []

    @contextmanager
    def __call__(self, seconds: float) -> Generator["_DeadlineScope"]:
        self.calls.append(seconds)
        yield _DeadlineScope()


class _DeadlineScope:
    cancelled_caught = False


def _discovery() -> MeetingDiscovery:
    return MeetingDiscovery(NOTE, meeting_ended=False, max_sequence=1, boundary_sequence=None)


def _page() -> SegmentPage:
    segment = CommittedSegment(SEGMENT, 1, "가" * 150, NOW)
    return SegmentPage(NOTE, meeting_ended=False, boundary_sequence=None, segments=(segment,))


def _page_for(note_id: Tsid) -> SegmentPage:
    """같은 판을 다른 회의로 씁니다. 동시 처리를 재는 테스트에만 필요합니다."""
    segment = CommittedSegment(SEGMENT, 1, "가" * 150, NOW)
    return SegmentPage(note_id, meeting_ended=False, boundary_sequence=None, segments=(segment,))


def _snapshot_for(note_id: Tsid) -> LiveSnapshot:
    return _snapshot(note_id=note_id)


def _snapshot(
    from_sequence: int = 1,
    to_sequence: int = 1,
    *,
    note_id: Tsid = NOTE,
    ended: bool = False,
    max_sequence: int | None = None,
    text: str = "가" * 150,
) -> LiveSnapshot:
    """구간에 맞는 발화를 채운 스냅샷입니다. 불변식이 배치와 범위의 일치를 요구합니다."""
    top = max_sequence if max_sequence is not None else to_sequence
    return LiveSnapshot(
        note_id=note_id,
        meeting_ended=ended,
        max_sequence=top,
        boundary_sequence=top if ended else None,
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        context_from_sequence=None,
        window=(),
        batch=tuple(
            Utterance(SEGMENT, sequence, text, None)
            for sequence in range(from_sequence, to_sequence + 1)
        ),
        proposals=(),
    )


def _result() -> ClassificationResult:
    return ClassificationResult(
        model_input=ModelInput((), (), ()),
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


def _attempt(
    status: AttemptStatus,
    *,
    retry_count: int = 0,
    payload: bytes | None = PAYLOAD,
    payload_hash: str | None = PAYLOAD_HASH,
) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=RUN,
        note_id=NOTE,
        from_sequence=1,
        to_sequence=1,
        snapshot_key="b" * 64 if payload is not None else None,
        payload=payload,
        payload_hash=payload_hash,
        status=status,
        retry_count=retry_count,
        failure="retry" if status is AttemptStatus.RETRYABLE_FAILURE else None,
    )


__all__ = [
    "asyncio",
    "Generator",
    "Sequence",
    "contextmanager",
    "replace",
    "UTC",
    "datetime",
    "pytest",
    "ClassificationResult",
    "LiveSnapshot",
    "ApplyResult",
    "CommittedSegment",
    "LiveProgress",
    "MeetingDiscovery",
    "PreparedApply",
    "PreparedAttempt",
    "SegmentPage",
    "Tsid",
    "parse_tsid",
    "LiveAuthError",
    "LiveContractError",
    "LiveRecoveryTransientError",
    "LiveRetryableError",
    "LiveSnapshotRequeryError",
    "LiveSnapshotStoppedError",
    "LiveUnknownApplyResultError",
    "ApplyRequestWriter",
    "TokenCodec",
    "LiveDispatchService",
    "ApplyStatus",
    "AttemptStatus",
    "LaneStatus",
    "FakeApplyRequestWriter",
    "FakeContextClassifier",
    "FakeLiveProgressRepository",
    "FakeLiveRuns",
    "FakeLiveSource",
    "Running",
    "NOW",
    "COMPLETED",
    "NOTE",
    "RUN",
    "SEGMENT",
    "PAYLOAD",
    "PAYLOAD_HASH",
    "_Tokenizer",
    "_Clock",
    "_Monotonic",
    "_RunKeys",
    "_Deadlines",
    "_DeadlineScope",
    "_discovery",
    "_page",
    "_page_for",
    "_snapshot",
    "_snapshot_for",
    "_result",
    "_attempt",
]
