import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable

from heymoa.application.dto.meeting_analysis.input import AppliedRangeDto, MeetingInputDto
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.result import RegionFailureDto
from heymoa.application.interfaces.meeting_analysis import MeetingProgressReader
from heymoa.application.policies.meeting_analysis import ReadinessWaitPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.value_objects.live_dispatch import (
    ApplyStatus,
    AttemptStatus,
    LaneStatus,
)

__all__ = ["MeetingReadinessService", "assess_readiness"]

logger = logging.getLogger(__name__)


class MeetingReadinessService:
    def __init__(
        self,
        progress: MeetingProgressReader,
        wait: ReadinessWaitPolicy,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._progress = progress
        self._wait = wait
        self._sleep = sleep
        self._monotonic = monotonic

    async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        """모델 호출 전 준비를 확인합니다. None은 준비 성공이고, 취소는 전파합니다.

        AI 진행 기록이 요청의 종료 경계를 아직 못 따라왔으면(NOT_READY) 상한까지 다시 봅니다. 목표는 요청에
        실린 최종 경계이고 상한은 lane 이 막혔을 때 끝내는 안전장치입니다. 요청의 원본 사실은 기다려도 바뀌지
        않으므로 다른 실패는 바로 돌려줍니다.
        """
        if failure := _source_failure(inputs):
            return failure
        deadline = self._monotonic() + self._wait.timeout_seconds
        while True:
            failure = await self._assess(inputs)
            if failure is None or failure.code != "NOT_READY" or self._monotonic() >= deadline:
                return failure
            await self._sleep(self._wait.interval_seconds)

    async def _assess(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        try:
            history = await self._progress.find_by_note_id(inputs.note_id)
        except Exception as error:
            logger.warning(
                "회의 분석 진행 조회 실패: note_id=%s error=%s %s",
                inputs.note_id,
                type(error).__name__,
                failure_where(error),
            )
            return RegionFailureDto("PROGRESS_READ_FAILED", "AI 진행 이력을 읽지 못했습니다.")
        return assess_readiness(inputs, history)


def assess_readiness(
    inputs: MeetingInputDto, history: AnalysisProgressDto
) -> RegionFailureDto | None:
    """원본과 같은 읽기의 반영 사실만 사용합니다. 이후 recover_run 성공은 입력으로 받지 않습니다."""
    if failure := _source_failure(inputs):
        return failure
    if failure := _progress_failure(inputs, history):
        return failure
    return _apply_failure(inputs, history)


def _source_failure(inputs: MeetingInputDto) -> RegionFailureDto | None:
    read = inputs.read
    if not read.apply_order_known:
        return RegionFailureDto(
            "SOURCE_BINDING_UNAVAILABLE", "반영 이력의 실제 종결 순서를 확인할 수 없습니다."
        )
    if not read.complete or not read.consistent:
        return RegionFailureDto(
            "NEW_SOURCE_REQUIRED", "원본과 반영 사실을 완전하고 일관되게 다시 읽어야 합니다."
        )
    if not read.meeting_ended or read.boundary_sequence is None:
        return RegionFailureDto("NOT_READY", "회의 종료 경계가 아직 준비되지 않았습니다.")
    if len(inputs.utterances) != read.boundary_sequence or any(
        item.sequence != index for index, item in enumerate(inputs.utterances, 1)
    ):
        return RegionFailureDto("NEW_SOURCE_REQUIRED", "종료 경계까지의 전체 전사가 필요합니다.")
    if read.boundary_sequence == 0 and (
        inputs.proposals or read.applies or read.speaker_source_segment_ids
    ):
        return RegionFailureDto(
            "NEW_SOURCE_REQUIRED", "빈 전사와 명제·반영 이력이 일치하지 않습니다."
        )
    if any(item.to_sequence > read.boundary_sequence for item in read.applies):
        return RegionFailureDto("NEW_SOURCE_REQUIRED", "반영 이력이 종료 경계를 벗어났습니다.")
    if read.boundary_sequence > 0:
        return _speaker_failure(inputs)
    return None


def _speaker_failure(inputs: MeetingInputDto) -> RegionFailureDto | None:
    read = inputs.read
    if not read.speakers_processed:
        # 화자 분리 잡이 없거나 실패한 회의는 화자 정보 없이 분석합니다. 서버는 기다릴 화자 분리가 있으면 요청하지 않습니다
        if read.speaker_source_segment_ids is not None:
            return RegionFailureDto(
                "NEW_SOURCE_REQUIRED", "화자 처리를 하지 않았는데 처리 대상 발화가 있습니다."
            )
        return None
    if (
        read.transcript_revision is not None
        and read.speaker_source_revision is not None
        and read.transcript_revision != read.speaker_source_revision
    ):
        return RegionFailureDto(
            "NEW_SOURCE_REQUIRED", "화자 처리 대상과 현재 전사 버전이 다릅니다."
        )
    if read.speaker_source_segment_ids is not None:
        if set(read.speaker_source_segment_ids) != {item.id for item in inputs.utterances}:
            return RegionFailureDto(
                "NEW_SOURCE_REQUIRED", "화자 처리 대상과 전체 전사 ID가 다릅니다."
            )
        return None
    if None in (read.transcript_revision, read.speaker_revision, read.speaker_source_revision):
        return RegionFailureDto(
            "SOURCE_BINDING_UNAVAILABLE",
            "전사·화자 버전과 화자 처리 대상의 저장 출처를 확인할 수 없습니다.",
        )
    return None


def _progress_failure(
    inputs: MeetingInputDto, history: AnalysisProgressDto
) -> RegionFailureDto | None:
    progress = history.progress
    boundary = inputs.read.boundary_sequence
    if progress is None:
        if boundary == 0:
            return None
        return RegionFailureDto("NOT_READY", "AI 소비 진행이 아직 없습니다.")
    if progress.note_id != inputs.note_id:
        return RegionFailureDto("PROGRESS_READ_FAILED", "요청과 다른 회의의 진행 이력입니다.")
    # AI 가 종료 경계를 아직 기록하지 않았을 뿐이면 요청의 최종 경계를 믿고 소비가 거기 닿았는지만 봅니다
    if progress.watermark_sequence != boundary or progress.boundary_sequence not in (
        None,
        boundary,
    ):
        return RegionFailureDto("NOT_READY", "AI 소비 진행과 입력의 종료 경계가 일치하지 않습니다.")
    if progress.lane_status is not LaneStatus.ACTIVE:
        return RegionFailureDto("NOT_READY", "AI 소비가 차단되어 있습니다.")
    if any(item.status.is_open for item in history.attempts):
        return RegionFailureDto("NOT_READY", "아직 종결되지 않은 AI 시도가 있습니다.")
    if _has_pending_reprocess(history):
        return RegionFailureDto("NOT_READY", "재처리를 기다리는 AI 구간이 있습니다.")
    if any(boundary is None or item.to_sequence > boundary for item in history.attempts):
        return RegionFailureDto("NEW_SOURCE_REQUIRED", "AI 시도와 입력 범위가 일치하지 않습니다.")
    return None


def _has_pending_reprocess(history: AnalysisProgressDto) -> bool:
    """대기 칸에 있고 뒤의 처리가 아직 덮지 않은 구간입니다. 폴링이 다시 들어 채울 예정입니다."""
    processed = sorted(
        (item.from_sequence, item.to_sequence)
        for item in history.attempts
        if item.status is AttemptStatus.PROCESSED
    )
    return any(
        item.is_waiting and not _covers(item.from_sequence, item.to_sequence, processed)
        for item in history.attempts
    )


# 반영 상태와 시도 상태가 짝이 맞는 조합만 읽힌 구간입니다. REJECTED_OUTPUT 은 ai 자기 검증이 후보를
# 전부 버린 「적용 0」이라 부분 반영과 같은 사건입니다. server 가 payload 자체를
# 거절한 REJECTED_INVALID·REJECTED_STALE 은 유효했을 출력이 사라진 것이라 넣지 않습니다.
_READ_PAIRS = frozenset(
    {
        (ApplyStatus.APPLIED, AttemptStatus.PROCESSED),
        (ApplyStatus.PARTIAL_RECORDED, AttemptStatus.PROCESSED),
        (ApplyStatus.REJECTED_OUTPUT, AttemptStatus.PROCESSED),
        # 0020 이 옛 ABANDONED 를 FAILED 로 옮겼습니다. 지금 lane 은 REJECTED_OUTPUT 을 늘
        # PROCESSED 로 닫으므로 이 짝은 이관한 행에만 있습니다.
        (ApplyStatus.REJECTED_OUTPUT, AttemptStatus.FAILED),
    }
)


def _apply_failure(
    inputs: MeetingInputDto, history: AnalysisProgressDto
) -> RegionFailureDto | None:
    facts = inputs.read.applies
    attempts = {item.run_id: item for item in history.attempts}
    if failure := _matching_failure(inputs, history):
        return failure
    readable = [(fact.status, attempts[fact.run_id].status) in _READ_PAIRS for fact in facts]
    for index, fact in enumerate(facts):
        # 거절된 구간만 뒤의 읽힌 구간을 모읍니다. 거절은 드물어 전체가 제곱이 되지 않습니다.
        if not readable[index] and not _covers(
            fact.from_sequence,
            fact.to_sequence,
            _spans(item for later, item in enumerate(facts) if later > index and readable[later]),
        ):
            return RegionFailureDto(
                "NEW_SOURCE_REQUIRED", "거절된 구간의 후속 복구가 같은 읽기에 없습니다."
            )
    read = tuple(fact for fact, ok in zip(facts, readable, strict=True) if ok)
    if not _covers(1, len(inputs.utterances), _spans(read)):
        return RegionFailureDto(
            "NEW_SOURCE_REQUIRED", "전사 전체를 읽은 반영 이력을 확인할 수 없습니다."
        )
    return None


def _matching_failure(
    inputs: MeetingInputDto, history: AnalysisProgressDto
) -> RegionFailureDto | None:
    facts = inputs.read.applies
    attempts = {item.run_id: item for item in history.attempts}
    recorded = {item.run_id: item for item in facts}
    for attempt in history.attempts:
        if attempt.status is AttemptStatus.PROCESSED and attempt.run_id not in recorded:
            return RegionFailureDto(
                "NEW_SOURCE_REQUIRED", "반영 또는 포기 구간의 복구 근거가 원본 읽기에 없습니다."
            )
    for fact in facts:
        matched = attempts.get(fact.run_id)
        if matched is None or (matched.from_sequence, matched.to_sequence) != (
            fact.from_sequence,
            fact.to_sequence,
        ):
            return RegionFailureDto(
                "NEW_SOURCE_REQUIRED", "원본 읽기의 반영 실행·구간이 AI 이력과 다릅니다."
            )
        if fact.status is ApplyStatus.IN_PROGRESS:
            return RegionFailureDto("NOT_READY", "원본을 읽을 당시 반영 중인 실행이 있습니다.")
    return None


def _spans(ranges: Iterable[AppliedRangeDto]) -> list[tuple[int, int]]:
    return [(item.from_sequence, item.to_sequence) for item in ranges]


def _covers(start: int, end: int, spans: Iterable[tuple[int, int]]) -> bool:
    """`start`..`end` 의 줄이 구간들의 합에 전부 드나입니다. 구간 수에 대해 정렬 한 번입니다.

    `is_range_covered` 와 같은 판정이지만 줄마다 구간 목록을 다시 훑지 않습니다.
    """
    next_sequence = start
    for from_sequence, to_sequence in sorted(spans):
        if from_sequence > next_sequence:
            break
        next_sequence = max(next_sequence, to_sequence + 1)
    return next_sequence > end
