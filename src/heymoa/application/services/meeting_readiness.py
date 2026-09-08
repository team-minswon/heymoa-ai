import logging

from heymoa.application.dto.meeting_analysis.input import AppliedRange, MeetingInput
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.dto.meeting_analysis.result import RegionFailure
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisProgress
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

__all__ = ["MeetingReadinessCheck", "assess_readiness"]

logger = logging.getLogger(__name__)


class MeetingReadinessCheck:
    def __init__(self, progress: MeetingAnalysisProgress) -> None:
        self._progress = progress

    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        """모델 호출 전 준비를 확인합니다. None은 준비 성공이고, 취소는 전파합니다."""
        if failure := _source_failure(inputs):
            return failure
        try:
            history = await self._progress.load_progress(inputs.note_id)
        except Exception as error:
            logger.warning(
                "회의 분석 진행 조회 실패: note_id=%s error=%s",
                inputs.note_id,
                type(error).__name__,
            )
            return RegionFailure("PROGRESS_READ_FAILED", "AI 진행 이력을 읽지 못했습니다.")
        return assess_readiness(inputs, history)


def assess_readiness(inputs: MeetingInput, history: AnalysisProgress) -> RegionFailure | None:
    """원본과 같은 읽기의 반영 사실만 사용합니다. 이후 recover_run 성공은 입력으로 받지 않습니다."""
    if failure := _source_failure(inputs):
        return failure
    if failure := _progress_failure(inputs, history):
        return failure
    return _apply_failure(inputs, history)


def _source_failure(inputs: MeetingInput) -> RegionFailure | None:
    read = inputs.read
    if not read.apply_order_known:
        return RegionFailure(
            "SOURCE_BINDING_UNAVAILABLE", "반영 이력의 실제 종결 순서를 확인할 수 없습니다."
        )
    if not read.complete or not read.consistent:
        return RegionFailure(
            "NEW_SOURCE_REQUIRED", "원본과 반영 사실을 완전하고 일관되게 다시 읽어야 합니다."
        )
    if not read.meeting_ended or read.boundary_sequence is None:
        return RegionFailure(
            "NOT_READY", "회의 종료 경계 또는 화자 처리가 아직 준비되지 않았습니다."
        )
    if len(inputs.utterances) != read.boundary_sequence or any(
        item.sequence != index for index, item in enumerate(inputs.utterances, 1)
    ):
        return RegionFailure("NEW_SOURCE_REQUIRED", "종료 경계까지의 전체 전사가 필요합니다.")
    if read.boundary_sequence == 0 and (
        inputs.proposals or read.applies or read.speaker_source_segment_ids
    ):
        return RegionFailure("NEW_SOURCE_REQUIRED", "빈 전사와 명제·반영 이력이 일치하지 않습니다.")
    if any(item.to_sequence > read.boundary_sequence for item in read.applies):
        return RegionFailure("NEW_SOURCE_REQUIRED", "반영 이력이 종료 경계를 벗어났습니다.")
    if read.boundary_sequence > 0:
        return _speaker_failure(inputs)
    return None


def _speaker_failure(inputs: MeetingInput) -> RegionFailure | None:
    read = inputs.read
    if not read.speakers_processed:
        return RegionFailure("NOT_READY", "화자 처리가 아직 준비되지 않았습니다.")
    if (
        read.transcript_revision is not None
        and read.speaker_source_revision is not None
        and read.transcript_revision != read.speaker_source_revision
    ):
        return RegionFailure("NEW_SOURCE_REQUIRED", "화자 처리 대상과 현재 전사 버전이 다릅니다.")
    if read.speaker_source_segment_ids is not None:
        if set(read.speaker_source_segment_ids) != {item.id for item in inputs.utterances}:
            return RegionFailure("NEW_SOURCE_REQUIRED", "화자 처리 대상과 전체 전사 ID가 다릅니다.")
        return None
    if None in (read.transcript_revision, read.speaker_revision, read.speaker_source_revision):
        return RegionFailure(
            "SOURCE_BINDING_UNAVAILABLE",
            "전사·화자 버전과 화자 처리 대상의 저장 출처를 확인할 수 없습니다.",
        )
    return None


def _progress_failure(inputs: MeetingInput, history: AnalysisProgress) -> RegionFailure | None:
    progress = history.progress
    boundary = inputs.read.boundary_sequence
    if progress is None:
        if boundary == 0:
            return None
        return RegionFailure("NOT_READY", "AI 소비 진행이 아직 없습니다.")
    if progress.note_id != inputs.note_id:
        return RegionFailure("PROGRESS_READ_FAILED", "요청과 다른 회의의 진행 이력입니다.")
    if progress.boundary_sequence != boundary or progress.watermark_sequence != boundary:
        return RegionFailure("NOT_READY", "AI 소비 진행과 입력의 종료 경계가 일치하지 않습니다.")
    if progress.lane_status is not LaneStatus.ACTIVE:
        return RegionFailure("NOT_READY", "AI 소비가 차단되어 있습니다.")
    if any(item.status.is_unresolved for item in history.attempts):
        return RegionFailure("NOT_READY", "아직 종결되지 않은 AI 시도가 있습니다.")
    if any(boundary is None or item.to_sequence > boundary for item in history.attempts):
        return RegionFailure("NEW_SOURCE_REQUIRED", "AI 시도와 입력 범위가 일치하지 않습니다.")
    return None


def _apply_failure(inputs: MeetingInput, history: AnalysisProgress) -> RegionFailure | None:
    facts = inputs.read.applies
    attempts = {item.run_id: item for item in history.attempts}
    if failure := _matching_failure(inputs, history):
        return failure
    successful = tuple(
        (index, fact)
        for index, fact in enumerate(facts)
        if fact.status is ApplyStatus.APPLIED
        and attempts[fact.run_id].status is AttemptStatus.PROCESSED
    )
    for index, fact in enumerate(facts):
        if (index, fact) not in successful and not _covers(
            fact.from_sequence,
            fact.to_sequence,
            tuple(item for order, item in successful if order > index),
        ):
            return RegionFailure(
                "NEW_SOURCE_REQUIRED", "실패·부분 반영 구간의 후속 복구가 같은 읽기에 없습니다."
            )
    if not _covers(1, len(inputs.utterances), tuple(item for _, item in successful)):
        return RegionFailure("NEW_SOURCE_REQUIRED", "전사 전체의 성공 반영을 확인할 수 없습니다.")
    return None


def _matching_failure(inputs: MeetingInput, history: AnalysisProgress) -> RegionFailure | None:
    facts = inputs.read.applies
    attempts = {item.run_id: item for item in history.attempts}
    recorded = {item.run_id: item for item in facts}
    for attempt in history.attempts:
        if attempt.run_id not in recorded and attempt.status is not AttemptStatus.STALE:
            return RegionFailure(
                "NEW_SOURCE_REQUIRED", "반영 또는 포기 구간의 복구 근거가 원본 읽기에 없습니다."
            )
    for fact in facts:
        matched = attempts.get(fact.run_id)
        if matched is None or (matched.from_sequence, matched.to_sequence) != (
            fact.from_sequence,
            fact.to_sequence,
        ):
            return RegionFailure(
                "NEW_SOURCE_REQUIRED", "원본 읽기의 반영 실행·구간이 AI 이력과 다릅니다."
            )
        if fact.status is ApplyStatus.IN_PROGRESS:
            return RegionFailure("NOT_READY", "원본을 읽을 당시 반영 중인 실행이 있습니다.")
    return None


def _covers(start: int, end: int, ranges: tuple[AppliedRange, ...]) -> bool:
    next_sequence = start
    for item in sorted(ranges, key=lambda value: value.from_sequence):
        if item.from_sequence > next_sequence:
            break
        next_sequence = max(next_sequence, item.to_sequence + 1)
    return next_sequence > end
