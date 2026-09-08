import asyncio
from dataclasses import replace

import pytest

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.meeting_analysis.input import AppliedRange, MeetingInput
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck, assess_readiness
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus


@pytest.fixture
def history(meeting: MeetingInput) -> AnalysisProgress:
    return AnalysisProgress(
        LiveProgress(meeting.note_id, 4, 4),
        (AnalysisAttempt(Tsid(300), meeting.note_id, 1, 4, AttemptStatus.PROCESSED),),
    )


def test_전체_전사와_같은_읽기의_반영_성공이_준비_기준입니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    assert assess_readiness(meeting, history) is None


@pytest.mark.parametrize(
    "status", [status for status in ApplyStatus if status is not ApplyStatus.APPLIED]
)
def test_cursor와_PROCESSED는_전량_반영의_증거가_아닙니다(
    meeting: MeetingInput, history: AnalysisProgress, status: ApplyStatus
) -> None:
    source = replace(
        meeting,
        read=replace(meeting.read, applies=(replace(meeting.read.applies[0], status=status),)),
    )
    assert assess_readiness(source, history) is not None


@pytest.mark.parametrize(
    "status", [status for status in AttemptStatus if status is not AttemptStatus.PROCESSED]
)
def test_소비_미해결과_포기를_성공으로_바꾸지_않습니다(
    meeting: MeetingInput, history: AnalysisProgress, status: AttemptStatus
) -> None:
    changed = replace(history, attempts=(replace(history.attempts[0], status=status),))
    assert assess_readiness(meeting, changed) is not None


@pytest.mark.parametrize(
    "change",
    [
        "incomplete",
        "inconsistent",
        "speakers",
        "boundary",
        "ended",
        "transcript",
        "speaker_source",
        "speaker_mismatch",
        "transcript_version",
        "speaker_version",
    ],
)
def test_전체_입력이_준비되지_않으면_성공하지_않습니다(
    meeting: MeetingInput, history: AnalysisProgress, change: str
) -> None:
    read = {
        "incomplete": replace(meeting.read, complete=False),
        "inconsistent": replace(meeting.read, consistent=False),
        "speakers": replace(meeting.read, speakers_processed=False),
        "boundary": replace(meeting.read, boundary_sequence=None),
        "ended": replace(meeting.read, meeting_ended=False),
        "transcript": replace(meeting.read, boundary_sequence=5),
        "speaker_source": replace(meeting.read, speaker_source_revision=None),
        "speaker_mismatch": replace(meeting.read, speaker_source_revision=0),
        "transcript_version": replace(meeting.read, transcript_revision=None),
        "speaker_version": replace(meeting.read, speaker_revision=None),
    }[change]
    assert assess_readiness(replace(meeting, read=read), history) is not None


@pytest.mark.parametrize("change", ["absent", "cursor", "boundary", "blocked", "wrong_note"])
def test_AI_진행_사실도_입력과_일치해야_합니다(
    meeting: MeetingInput, history: AnalysisProgress, change: str
) -> None:
    progress = LiveProgress(meeting.note_id, 4, 4)
    changed = {
        "absent": AnalysisProgress(None, ()),
        "cursor": replace(history, progress=replace(progress, watermark_sequence=3)),
        "boundary": replace(history, progress=replace(progress, boundary_sequence=5)),
        "blocked": replace(
            history, progress=replace(progress, lane_status=LaneStatus.BLOCKED_CONTRACT)
        ),
        "wrong_note": AnalysisProgress(replace(progress, note_id=Tsid(999)), ()),
    }[change]
    assert assess_readiness(meeting, changed) is not None


def test_T1_옛_원본은_T2_반영_T3_진행_성공으로_승격하지_않습니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    old = replace(
        meeting,
        proposals=(),
        read=replace(
            meeting.read,
            applies=(replace(meeting.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED),),
        ),
    )
    failure = assess_readiness(old, history)
    assert failure is not None and failure.code == "NEW_SOURCE_REQUIRED"


def test_같은_읽기의_후속_성공으로_복구한_구간은_영구_차단하지_않습니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    failed = replace(meeting.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED)
    repaired = AppliedRange(Tsid(250), 1, 4, ApplyStatus.APPLIED)
    source = replace(meeting, read=replace(meeting.read, applies=(failed, repaired)))
    observed = replace(
        history, attempts=(*history.attempts, replace(history.attempts[0], run_id=repaired.run_id))
    )
    assert assess_readiness(source, observed) is None


def test_과거_성공으로_후발_부분_반영을_덮지_않습니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    failed = AppliedRange(Tsid(301), 1, 4, ApplyStatus.PARTIAL_RECORDED)
    source = replace(meeting, read=replace(meeting.read, applies=(*meeting.read.applies, failed)))
    observed = replace(
        history, attempts=(*history.attempts, replace(history.attempts[0], run_id=failed.run_id))
    )
    assert assess_readiness(source, observed) is not None


def test_부분_구간만_복구한_것은_전체_복구가_아닙니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    failed = replace(meeting.read.applies[0], status=ApplyStatus.REJECTED_OUTPUT)
    repaired = AppliedRange(Tsid(301), 1, 3, ApplyStatus.APPLIED)
    source = replace(meeting, read=replace(meeting.read, applies=(failed, repaired)))
    observed = replace(
        history,
        attempts=(
            *history.attempts,
            replace(history.attempts[0], run_id=repaired.run_id, to_sequence=3),
        ),
    )
    assert assess_readiness(source, observed) is not None


def test_복구를_증명하지_못하는_포기_이력은_빈_성공이_아닙니다(
    meeting: MeetingInput, history: AnalysisProgress
) -> None:
    abandoned = replace(history.attempts[0], run_id=Tsid(200), status=AttemptStatus.ABANDONED)
    assert (
        assess_readiness(meeting, replace(history, attempts=(*history.attempts, abandoned)))
        is not None
    )


@pytest.mark.parametrize("gap", [False, True])
def test_성공_반영_구간의_합이_전사_전체를_덮어야_합니다(
    meeting: MeetingInput, history: AnalysisProgress, gap: bool
) -> None:
    facts = (
        AppliedRange(Tsid(300), 1, 2, ApplyStatus.APPLIED),
        AppliedRange(Tsid(301), 4 if gap else 3, 4, ApplyStatus.APPLIED),
    )
    source = replace(meeting, read=replace(meeting.read, applies=facts))
    observed = replace(
        history,
        attempts=tuple(
            AnalysisAttempt(
                item.run_id,
                meeting.note_id,
                item.from_sequence,
                item.to_sequence,
                AttemptStatus.PROCESSED,
            )
            for item in facts
        ),
    )
    assert (assess_readiness(source, observed) is not None) is gap


def test_정상_빈_회의는_이전_시도가_없어도_준비됩니다(meeting: MeetingInput) -> None:
    empty = replace(
        meeting,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(meeting.read, boundary_sequence=0, applies=()),
    )
    assert assess_readiness(empty, AnalysisProgress(None, ())) is None


class FailingProgress:
    def __init__(self, failure: BaseException) -> None:
        self.failure = failure

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        raise self.failure


async def test_진행_조회_실패가_정상_빈_회의로_바뀌지_않습니다(meeting: MeetingInput) -> None:
    failure = await MeetingReadinessCheck(FailingProgress(RuntimeError("DB failure"))).find_failure(
        meeting
    )
    assert failure is not None and failure.code == "PROGRESS_READ_FAILED"


async def test_준비_조회_취소를_실패_결과로_삼키지_않습니다(meeting: MeetingInput) -> None:
    with pytest.raises(asyncio.CancelledError):
        await MeetingReadinessCheck(FailingProgress(asyncio.CancelledError())).find_failure(meeting)
