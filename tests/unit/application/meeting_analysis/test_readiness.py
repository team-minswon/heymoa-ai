import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.live.dispatch import LiveProgressDto
from heymoa.application.dto.meeting_analysis.input import AppliedRangeDto, MeetingInputDto
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttemptDto, AnalysisProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import ReadinessWaitPolicy
from heymoa.application.services.meeting_analysis.meeting_readiness_service import (
    MeetingReadinessService,
    assess_readiness,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

NOW = datetime(2026, 9, 29, 9, 0, tzinfo=UTC)


@pytest.fixture
def history(meeting: MeetingInputDto) -> AnalysisProgressDto:
    return AnalysisProgressDto(
        LiveProgressDto(meeting.note_id, 4, 4),
        (AnalysisAttemptDto(Tsid(300), meeting.note_id, 1, 4, AttemptStatus.PROCESSED),),
    )


def test_전체_전사와_같은_읽기의_반영_성공이_준비_기준입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    assert assess_readiness(meeting, history) is None


@pytest.mark.parametrize(
    "status",
    [
        status
        for status in ApplyStatus
        if status
        not in (ApplyStatus.APPLIED, ApplyStatus.PARTIAL_RECORDED, ApplyStatus.REJECTED_OUTPUT)
    ],
)
def test_거절된_반영은_PROCESSED여도_읽힌_구간이_아닙니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto, status: ApplyStatus
) -> None:
    source = replace(
        meeting,
        read=replace(meeting.read, applies=(replace(meeting.read.applies[0], status=status),)),
    )
    assert assess_readiness(source, history) is not None


def test_부분_반영은_PROCESSED가_같은_구간을_읽은_증거입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    partial = replace(meeting.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED)
    source = replace(meeting, read=replace(meeting.read, applies=(partial,)))

    assert assess_readiness(source, history) is None


def test_이관한_옛_포기_시도의_적용_0_구간도_읽은_증거입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """0020 이 옛 ABANDONED 를 FAILED 로 옮겼습니다. 서버가 REJECTED_OUTPUT 으로 닫은 구간이면 읽힌 것입니다."""
    rejected = replace(meeting.read.applies[0], status=ApplyStatus.REJECTED_OUTPUT)
    source = replace(meeting, read=replace(meeting.read, applies=(rejected,)))
    migrated = replace(
        history, attempts=(replace(history.attempts[0], status=AttemptStatus.FAILED),)
    )

    assert assess_readiness(source, migrated) is None


@pytest.mark.parametrize("status", [ApplyStatus.REJECTED_INVALID, ApplyStatus.REJECTED_STALE])
def test_server가_거절한_구간은_포기해도_읽힌_구간이_아닙니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto, status: ApplyStatus
) -> None:
    """payload 자체가 거절되면 유효했을 출력이 통째로 사라진 것이라 복구 없이는 준비되지 않습니다."""
    rejected = replace(meeting.read.applies[0], status=status)
    source = replace(meeting, read=replace(meeting.read, applies=(rejected,)))
    failed = replace(history, attempts=(replace(history.attempts[0], status=AttemptStatus.FAILED),))

    assert assess_readiness(source, failed) is not None


@pytest.mark.parametrize(
    "status", [status for status in AttemptStatus if status is not AttemptStatus.PROCESSED]
)
def test_소비_미해결과_포기를_성공으로_바꾸지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto, status: AttemptStatus
) -> None:
    changed = replace(history, attempts=(replace(history.attempts[0], status=status),))
    assert assess_readiness(meeting, changed) is not None


def test_화자_처리를_안_한_회의는_화자_정보_없이_준비됩니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """화자 분리 잡이 없거나 실패한 회의입니다. 서버는 기다릴 화자 분리가 있으면 요청하지 않습니다."""
    read = replace(meeting.read, speakers_processed=False, speaker_source_segment_ids=None)
    assert assess_readiness(replace(meeting, read=read), history) is None


def test_화자_처리를_안_했는데_처리_대상이_있으면_새_원본이_필요합니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    ids = tuple(item.id for item in meeting.utterances)
    read = replace(meeting.read, speakers_processed=False, speaker_source_segment_ids=ids)
    failure = assess_readiness(replace(meeting, read=read), history)
    assert failure is not None and failure.code == "NEW_SOURCE_REQUIRED"


@pytest.mark.parametrize(
    "change",
    [
        "incomplete",
        "inconsistent",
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
    meeting: MeetingInputDto, history: AnalysisProgressDto, change: str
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
    meeting: MeetingInputDto, history: AnalysisProgressDto, change: str
) -> None:
    progress = LiveProgressDto(meeting.note_id, 4, 4)
    changed = {
        "absent": AnalysisProgressDto(None, ()),
        "cursor": replace(history, progress=replace(progress, watermark_sequence=3)),
        "boundary": replace(history, progress=replace(progress, boundary_sequence=5)),
        "blocked": replace(
            history, progress=replace(progress, lane_status=LaneStatus.BLOCKED_CONTRACT)
        ),
        "wrong_note": AnalysisProgressDto(replace(progress, note_id=Tsid(999)), ()),
    }[change]
    assert assess_readiness(meeting, changed) is not None


def test_부분_반영은_명제가_비어도_완전한_전사를_읽은_근거입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    old = replace(
        meeting,
        proposals=(),
        read=replace(
            meeting.read,
            applies=(replace(meeting.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED),),
        ),
    )
    assert assess_readiness(old, history) is None


def test_같은_읽기의_후속_성공으로_복구한_구간은_영구_차단하지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    failed = replace(meeting.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED)
    repaired = AppliedRangeDto(Tsid(250), 1, 4, ApplyStatus.APPLIED)
    source = replace(meeting, read=replace(meeting.read, applies=(failed, repaired)))
    observed = replace(
        history, attempts=(*history.attempts, replace(history.attempts[0], run_id=repaired.run_id))
    )
    assert assess_readiness(source, observed) is None


def test_후발_부분_반영도_같은_구간을_읽은_근거입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    failed = AppliedRangeDto(Tsid(301), 1, 4, ApplyStatus.PARTIAL_RECORDED)
    source = replace(meeting, read=replace(meeting.read, applies=(*meeting.read.applies, failed)))
    observed = replace(
        history, attempts=(*history.attempts, replace(history.attempts[0], run_id=failed.run_id))
    )
    assert assess_readiness(source, observed) is None


def test_부분_구간만_복구한_것은_전체_복구가_아닙니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    failed = replace(meeting.read.applies[0], status=ApplyStatus.REJECTED_INVALID)
    repaired = AppliedRangeDto(Tsid(301), 1, 3, ApplyStatus.APPLIED)
    source = replace(meeting, read=replace(meeting.read, applies=(failed, repaired)))
    observed = replace(
        history,
        attempts=(
            *history.attempts,
            replace(history.attempts[0], run_id=repaired.run_id, to_sequence=3),
        ),
    )
    assert assess_readiness(source, observed) is not None


def test_원본_읽기에_없는_처리_이력은_빈_성공이_아닙니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    unrecorded = replace(history.attempts[0], run_id=Tsid(200))
    assert (
        assess_readiness(meeting, replace(history, attempts=(*history.attempts, unrecorded)))
        is not None
    )


def test_실패한_시도는_같은_구간이_뒤에_처리됐으면_준비를_막지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    failed = replace(history.attempts[0], run_id=Tsid(200), status=AttemptStatus.FAILED)
    assert assess_readiness(meeting, replace(history, attempts=(failed, *history.attempts))) is None


@pytest.mark.parametrize("gap", [False, True])
def test_읽힌_반영_구간의_합이_전사_전체를_덮어야_합니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto, gap: bool
) -> None:
    facts = (
        AppliedRangeDto(Tsid(300), 1, 2, ApplyStatus.APPLIED),
        AppliedRangeDto(Tsid(301), 4 if gap else 3, 4, ApplyStatus.APPLIED),
    )
    source = replace(meeting, read=replace(meeting.read, applies=facts))
    observed = replace(
        history,
        attempts=tuple(
            AnalysisAttemptDto(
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


def test_정상_빈_회의는_이전_시도가_없어도_준비됩니다(meeting: MeetingInputDto) -> None:
    empty = replace(
        meeting,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(meeting.read, boundary_sequence=0, applies=()),
    )
    assert assess_readiness(empty, AnalysisProgressDto(None, ())) is None


def test_AI가_종료_경계를_아직_기록하지_않았어도_소비가_경계에_닿았으면_준비됩니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """회의 종료 직후의 요청입니다. 요청의 경계는 최종값이라 AI 진행 기록이 늦은 것만으로 막지 않습니다."""
    lagging = replace(history, progress=LiveProgressDto(meeting.note_id, 4, None))
    assert assess_readiness(meeting, lagging) is None


class FailingProgress:
    def __init__(self, failure: BaseException) -> None:
        self.failure = failure

    async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
        raise self.failure


NO_WAIT = ReadinessWaitPolicy(timeout_seconds=0, interval_seconds=1)


async def test_진행_조회_실패가_정상_빈_회의로_바뀌지_않습니다(meeting: MeetingInputDto) -> None:
    failure = await MeetingReadinessService(
        FailingProgress(RuntimeError("DB failure")), NO_WAIT
    ).find_failure(meeting)
    assert failure is not None and failure.code == "PROGRESS_READ_FAILED"


async def test_준비_조회_취소를_실패_결과로_삼키지_않습니다(meeting: MeetingInputDto) -> None:
    with pytest.raises(asyncio.CancelledError):
        await MeetingReadinessService(
            FailingProgress(asyncio.CancelledError()), NO_WAIT
        ).find_failure(meeting)


class ChangingProgress:
    """부를 때마다 다음 진행을 돌려주고, 다 쓰면 마지막 것을 계속 돌려줍니다."""

    def __init__(self, *histories: AnalysisProgressDto) -> None:
        self.histories = histories
        self.reads = 0

    async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
        self.reads += 1
        return self.histories[min(self.reads, len(self.histories)) - 1]


class Clock:
    """잠든 만큼만 시간이 흐르는 가짜 시계입니다."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _waiting(progress: ChangingProgress, clock: Clock) -> MeetingReadinessService:
    wait = ReadinessWaitPolicy(timeout_seconds=3, interval_seconds=1)
    return MeetingReadinessService(progress, wait, sleep=clock.sleep, monotonic=clock.monotonic)


async def test_AI_진행이_요청의_종료_경계를_따라오면_기다렸다가_준비됩니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    behind = replace(history, progress=LiveProgressDto(meeting.note_id, 3, None))
    clock = Clock()
    failure = await _waiting(ChangingProgress(behind, history), clock).find_failure(meeting)
    assert (failure, clock.sleeps) == (None, [1])


async def test_상한까지_따라오지_않으면_NOT_READY로_끝냅니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    behind = replace(history, progress=LiveProgressDto(meeting.note_id, 3, None))
    clock = Clock()
    failure = await _waiting(ChangingProgress(behind), clock).find_failure(meeting)
    assert (failure is not None and failure.code, clock.sleeps) == ("NOT_READY", [1, 1, 1])


async def test_요청의_원본_사실이_막는_실패는_기다리지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """요청에 실린 반영 사실은 기다려도 바뀌지 않습니다. 새 원본은 서버가 다시 읽어야 합니다."""
    rejected = replace(meeting.read.applies[0], status=ApplyStatus.REJECTED_INVALID)
    source = replace(meeting, read=replace(meeting.read, applies=(rejected,)))
    clock = Clock()
    failure = await _waiting(ChangingProgress(history), clock).find_failure(source)
    assert (failure is not None and failure.code, clock.sleeps) == ("NEW_SOURCE_REQUIRED", [])


def test_적용_0_으로_닫힌_run_도_그_구간의_성공_반영입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """서버는 변경 0개·버림 있는 run 을 `REJECTED_OUTPUT` 으로 닫습니다. 그 구간은 처리된 것입니다."""
    source = replace(
        meeting,
        read=replace(
            meeting.read,
            applies=(replace(meeting.read.applies[0], status=ApplyStatus.REJECTED_OUTPUT),),
        ),
    )
    assert assess_readiness(source, history) is None


WAITING_RUN = Tsid(301)
"""배달 상한에 닿아 대기 칸으로 간 시도입니다. 서버에는 적용 기록이 없습니다."""


def _waiting_attempt(
    meeting: MeetingInputDto, *, next_attempt_at: datetime | None
) -> AnalysisAttemptDto:
    return AnalysisAttemptDto(
        WAITING_RUN, meeting.note_id, 1, 4, AttemptStatus.FAILED, next_attempt_at=next_attempt_at
    )


def test_재처리를_기다리는_대기_칸이_있으면_기다립니다(meeting: MeetingInputDto) -> None:
    """회의 끝에 실패한 구간은 폴링이 다시 들어 채웁니다. 원본을 다시 읽으라고 끝내면 그 재처리를 버립니다."""
    source = replace(meeting, read=replace(meeting.read, applies=()))
    history = AnalysisProgressDto(
        LiveProgressDto(meeting.note_id, 4, 4), (_waiting_attempt(meeting, next_attempt_at=NOW),)
    )

    assert assess_readiness(source, history).code == "NOT_READY"  # type: ignore[union-attr]


def test_뒤의_처리로_덮였으면_아직_닫히지_않은_대기_칸도_기다리지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """재처리가 적용된 뒤 다음 확인 시각까지는 대기 칸이 열려 있습니다. 그 사이 분석을 막지 않습니다."""
    covered = replace(
        history, attempts=(*history.attempts, _waiting_attempt(meeting, next_attempt_at=NOW))
    )

    assert assess_readiness(meeting, covered) is None


def test_뒤의_처리로_닫힌_대기_칸은_지금과_같이_읽습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    closed = replace(
        history, attempts=(*history.attempts, _waiting_attempt(meeting, next_attempt_at=None))
    )

    assert assess_readiness(meeting, closed) is None


def test_반영_이력이_길어도_준비_판정은_선형_시간입니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    """반영 사실마다 읽힌 목록 전체를 다시 훑으면 긴 회의의 폴링마다 제곱 시간이 듭니다."""
    count = 20_000
    facts = tuple(AppliedRangeDto(Tsid(1000 + i), 1, 4, ApplyStatus.APPLIED) for i in range(count))
    source = replace(meeting, read=replace(meeting.read, applies=facts))
    observed = replace(
        history,
        attempts=tuple(
            AnalysisAttemptDto(item.run_id, meeting.note_id, 1, 4, AttemptStatus.PROCESSED)
            for item in facts
        ),
    )
    started = time.perf_counter()

    assert assess_readiness(source, observed) is None
    assert time.perf_counter() - started < 1.0


def test_긴_대기_칸이_뒤의_처리로_덮였는지는_줄마다_처리_목록을_다시_훑지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    lines = 20_000
    waiting = AnalysisAttemptDto(
        WAITING_RUN, meeting.note_id, 1, lines, AttemptStatus.FAILED, next_attempt_at=NOW
    )
    processed = tuple(
        AnalysisAttemptDto(
            Tsid(10_000 + line), meeting.note_id, line, line, AttemptStatus.PROCESSED
        )
        for line in range(lines, 0, -1)
    )
    source = replace(meeting, read=replace(meeting.read, applies=()))
    history = AnalysisProgressDto(LiveProgressDto(meeting.note_id, 4, 4), (waiting, *processed))
    started = time.perf_counter()

    failure = assess_readiness(source, history)

    assert failure is not None and failure.code != "NOT_READY", "덮인 대기 칸은 기다리지 않습니다"
    assert time.perf_counter() - started < 1.0
