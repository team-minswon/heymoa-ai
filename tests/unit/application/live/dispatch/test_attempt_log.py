"""시도가 로그로 서고 닫히는가. 실패는 버리지 않고 다시 드는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *
from tests.unit.application.live.dispatch.fakes import JUDGEMENT

from datetime import timedelta

from heymoa.application.dto.live import ChangeDto, CitationDto
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.interfaces.live.judge import (
    JudgeQuestion,
    JudgeUnavailableError,
    PropositionJudge,
)  # noqa: F401
from heymoa.domain.value_objects.proposals.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

import anyio


async def test_시도를_STARTED로_세우고_apply_뒤_PROCESSED로_닫으며_watermark를_전진합니다() -> None:
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)])
    classifier = FakeContextClassifier(_result())
    repository = FakeLiveProgresses()
    run_keys = _RunKeys(RUN)

    report = await _service(
        runs=runs, classifier=classifier, repository=repository, run_keys=run_keys
    ).tick()

    assert run_keys.calls == 1
    assert classifier.calls == [(_snapshot(), RUN.to_string())]
    assert runs.apply_calls == [(NOTE, RUN.to_string(), PAYLOAD)]
    assert [(item.run_key, item.status, item.delivery_count) for item in repository.log] == [
        (RUN, AttemptStatus.PROCESSED, 1)
    ]
    assert repository.progress[NOTE].watermark_sequence == 1
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_열린_시도는_분류_없이_서버에_결과를_되묻고_그것으로_닫습니다() -> None:
    repository = FakeLiveProgresses(attempts={NOTE: _attempt()})
    runs = _ScriptedRuns(recoveries=[ApplyResultDto(ApplyStatus.APPLIED)])
    classifier = FakeContextClassifier(_result())

    report = await _service(runs=runs, classifier=classifier, repository=repository).tick()

    assert classifier.calls == []
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]
    assert repository.find(RUN) == _attempt().as_processed()
    assert repository.progress[NOTE].watermark_sequence == 1
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_서버가_모르는_열린_시도는_INTERRUPTED로_닫고_다음_tick이_같은_구간을_다시_듭니다() -> (
    None
):
    repository = FakeLiveProgresses(attempts={NOTE: _attempt()})
    runs = _ScriptedRuns(
        recoveries=[None], snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )
    service = _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN_2))

    first = await service.tick()
    second = await service.tick()

    assert (first.notes[0].attempt_status, first.notes[0].error_type) == (
        AttemptStatus.FAILED,
        "INTERRUPTED",
    )
    assert repository.find(RUN) == _attempt().as_failed("INTERRUPTED")
    assert second.notes[0].attempt_status is AttemptStatus.PROCESSED
    assert repository.find(RUN_2) == AttemptDto(RUN_2, NOTE, 1, 1, delivery_count=2).as_processed(
        repository.find(RUN_2).record  # type: ignore[union-attr]
    )


async def test_결과_불명인_apply는_시도를_열어_두고_다음_tick이_서버에_되묻습니다() -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[LiveUnknownApplyResultError("timeout")],
        recoveries=[ApplyResultDto(ApplyStatus.APPLIED)],
    )
    service = _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN))

    first = await service.tick()
    second = await service.tick()

    assert (first.notes[0].attempt_status, first.notes[0].error_type) == (
        AttemptStatus.STARTED,
        "LiveUnknownApplyResultError",
    )
    assert runs.recovery_calls == [(NOTE, RUN.to_string())]
    assert second.notes[0].attempt_status is AttemptStatus.PROCESSED
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_일시_실패는_FAILED로_남기고_watermark를_두어_다음_tick이_다시_듭니다() -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(
        snapshots=[LiveRetryableError("connect"), _snapshot()],
        applies=[ApplyResultDto(ApplyStatus.APPLIED)],
    )
    service = _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN, RUN_2))

    first = await service.tick()
    second = await service.tick()

    assert (first.notes[0].attempt_status, first.notes[0].error_type) == (
        AttemptStatus.FAILED,
        "LiveRetryableError",
    )
    assert repository.find(RUN) == AttemptDto(RUN, NOTE, 1, 1).as_failed("LiveRetryableError")
    assert second.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_배달_상한에_닿으면_watermark를_전진시키고_다시_들_시각을_남깁니다() -> None:
    """버리는 것이 아닙니다. 대기 칸으로 옮겨 다음 배치를 막지 않고, backoff 뒤 다시 듭니다."""
    repository = FakeLiveProgresses()
    keys = [RUN, RUN_2, parse_tsid("0K9GVJT2C4Q2F")]
    runs = _ScriptedRuns(snapshots=[TimeoutError("model")] * LANE.delivery_limit)
    service = _service(runs=runs, repository=repository, run_keys=_RunKeys(*keys))

    for _ in range(LANE.delivery_limit):
        report = await service.tick()

    last = repository.find(keys[LANE.delivery_limit - 1])
    assert report.notes[0].attempt_status is AttemptStatus.FAILED
    assert repository.progress[NOTE].watermark_sequence == 1
    assert last is not None and last.delivery_count == LANE.delivery_limit
    assert last.next_attempt_at == NOW + timedelta(
        seconds=min(
            LANE.reprocess_backoff_seconds * 2 ** (LANE.delivery_limit - 1),
            LANE.reprocess_backoff_max_seconds,
        )
    )


async def test_상한_전의_실패에는_다시_들_시각이_없습니다() -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(snapshots=[LiveRetryableError("connect")])

    await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert repository.find(RUN).next_attempt_at is None  # type: ignore[union-attr]


async def test_모델_호출_마감을_넘기면_FAILED로_닫고_lane은_계속_돕니다() -> None:
    class _Stuck(FakeContextClassifier):
        async def classify(
            self, snapshot: LiveSnapshotDto, *, run_key: str
        ) -> ClassificationResultDto:
            await anyio.sleep(1)
            return self.result

    lane = LANE.model_copy(update={"model_timeout_seconds": 0.01})
    repository = FakeLiveProgresses()

    report = await _service(
        classifier=_Stuck(_result()), repository=repository, lane=lane, run_keys=_RunKeys(RUN)
    ).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.FAILED,
        "TimeoutError",
    )
    assert repository.find(RUN).failure == "TimeoutError"  # type: ignore[union-attr]
    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


@pytest.mark.parametrize(
    ("error", "lane_status"),
    [
        (LiveAuthError("401"), LaneStatus.BLOCKED_AUTH),
        (LiveContractError("shape"), LaneStatus.BLOCKED_CONTRACT),
        (LiveSnapshotStoppedError("404"), LaneStatus.STOPPED_NOT_FOUND),
    ],
)
async def test_재시도로_안_풀리는_실패는_lane을_세우고_시도를_FAILED로_닫습니다(
    error: BaseException, lane_status: LaneStatus
) -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(snapshots=[error])

    report = await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert (report.notes[0].attempt_status, report.notes[0].lane_status) == (
        AttemptStatus.FAILED,
        lane_status,
    )
    assert repository.progress[NOTE].lane_status is lane_status
    assert repository.find(RUN).failure == type(error).__name__  # type: ignore[union-attr]


async def test_요청_본문을_못_만들면_우리_계약이라_lane을_세웁니다() -> None:
    repository = FakeLiveProgresses()
    writer = _ScriptedWriter([ValueError("canonical json")])

    report = await _service(writer=writer, repository=repository).tick()

    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert report.notes[0].error_type == "LiveContractError"


@pytest.mark.parametrize(
    ("result", "failure"),
    [
        (
            ApplyResultDto(ApplyStatus.REJECTED_INVALID, "CONTEXT_APPLY_INVALID"),
            "CONTEXT_APPLY_INVALID",
        ),
        (ApplyResultDto(ApplyStatus.REJECTED_STALE), "REJECTED_STALE"),
    ],
)
async def test_서버_거절은_실패이고_같은_구간을_다시_듭니다(
    result: ApplyResultDto, failure: str
) -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(snapshots=[_snapshot()], applies=[result])

    report = await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.FAILED,
        failure,
    )
    assert repository.find(RUN).failure == failure  # type: ignore[union-attr]
    assert repository.progress[NOTE].watermark_sequence == 0


async def test_예상밖_예외도_시도를_FAILED로_닫아_다음_tick이_다시_듭니다() -> None:
    repository = FakeLiveProgresses()
    classifier = _ScriptedClassifier([RuntimeError("boom")])

    report = await _service(
        classifier=classifier, repository=repository, run_keys=_RunKeys(RUN)
    ).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.FAILED,
        "RuntimeError",
    )
    assert repository.progress[NOTE].lane_status is LaneStatus.ACTIVE


async def test_바깥이_취소하지_않은_취소는_그_회의의_오류로_보고합니다() -> None:
    """**올리면 워커가 조용히 끝납니다.** 워커는 `Exception` 만 받아 넘기고, 같은 tick 의 다른
    회의도 함께 끊깁니다. 바깥이 취소하지 않았으면 그 회의 하나의 오류입니다."""
    classifier = _ScriptedClassifier([asyncio.CancelledError()])

    report = await _service(classifier=classifier, run_keys=_RunKeys(RUN)).tick()

    assert report.notes[0].error_type == "CancelledError"


async def test_보내기_전의_취소는_시도를_닫습니다() -> None:
    """서버가 모르는 run 이라 닫아도 두 번 반영되지 않습니다. 열어 두면 stale 까지 아무도 못 잇습니다."""
    repository = FakeLiveProgresses()
    classifier = _ScriptedClassifier([asyncio.CancelledError()])

    await _service(classifier=classifier, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert [item.failure for item in repository.log] == ["INTERRUPTED"]


async def test_바깥의_취소는_그대로_올라가고_보내기_전이면_시도를_닫습니다() -> None:
    """배포 종료입니다. 재기동한 프로세스가 같은 구간을 새 run 으로 바로 잇습니다."""
    repository = FakeLiveProgresses()
    blocked = anyio.Event()

    class _Blocking(FakeContextClassifier):
        async def classify(
            self, snapshot: LiveSnapshotDto, *, run_key: str
        ) -> ClassificationResultDto:
            await blocked.wait()
            return self.result

    service = _service(
        classifier=_Blocking(_result()), repository=repository, run_keys=_RunKeys(RUN)
    )

    with anyio.move_on_after(0.05) as scope:
        await service.tick()

    assert (scope.cancelled_caught, [item.failure for item in repository.log]) == (
        True,
        ["INTERRUPTED"],
    )


@pytest.mark.parametrize(
    "lane_status",
    [LaneStatus.BLOCKED_AUTH, LaneStatus.BLOCKED_CONTRACT, LaneStatus.STOPPED_NOT_FOUND],
)
async def test_선_lane은_note_외부호출을_하지_않습니다(lane_status: LaneStatus) -> None:
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 0, None, lane_status, "blocked")})
    source = FakeLiveSource((_discovery(),), {NOTE: _page()})
    runs = _ScriptedRuns()

    report = await _service(source=source, runs=runs, repository=repository).tick()

    assert (source.segment_calls, runs.snapshot_calls) == ([], [])
    assert report.notes[0].lane_status is lane_status


async def test_스냅샷이_먼저_종료를_알리면_분류_전에_경계를_저장합니다() -> None:
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    await _service(runs=runs, repository=repository).tick()

    assert repository.progress[NOTE] == LiveProgressDto(NOTE, 1, 1)


async def test_끝난_회의는_외부호출_없이_비어_있는_보고를_냅니다() -> None:
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1)})
    source = FakeLiveSource((MeetingDiscoveryDto(NOTE, True, 1, 1),), {NOTE: _page()})

    report = await _service(source=source, repository=repository).tick()

    assert source.segment_calls == []
    assert report.notes[0].attempt_status is None


async def test_적용_0_으로_닫힌_run_은_처리이고_다시_들지_않습니다() -> None:
    """서버는 변경 0개·버림 있는 run 을 `REJECTED_OUTPUT` 으로 닫습니다. 다시 들면 가짜 실패입니다."""
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.REJECTED_OUTPUT, "private")]
    )

    report = await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert (report.notes[0].attempt_status, report.notes[0].error_type) == (
        AttemptStatus.PROCESSED,
        "REJECTED_OUTPUT",
    )
    assert repository.progress[NOTE].watermark_sequence == 1


async def test_cycle_은_머리에서_스냅숏_명제만_색인하고_임베딩은_부르지_않습니다() -> None:
    """임베딩은 외부 호출이라 잠금·ack 경로 밖의 색인 작업이 채웁니다."""
    index = _RecordingIndex()

    await _service(index=index).tick()

    assert (index.upserts, index.fills) == ([(NOTE, _snapshot().proposals)], [])


async def test_회의의_마지막_배치_뒤에도_cycle_은_스냅숏을_다시_읽지_않습니다() -> None:
    """마지막 명제는 색인 작업이 넣습니다. cycle 이 넣다 실패하면 뒤따를 cycle 이 없어 영영 빠졌습니다."""
    runs = _ScriptedRuns(
        snapshots=[_snapshot(ended=True)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    await _service(runs=runs).tick()

    assert len(runs.snapshot_calls) + len(runs.batch_snapshot_calls) == 1


async def test_색인이_실패해도_시도는_처리로_서고_그_유형이_따로_남습니다() -> None:
    index = _RecordingIndex(RuntimeError("db"))

    report = await _service(index=index).tick()

    assert (report.notes[0].attempt_status, report.notes[0].index_error_type) == (
        AttemptStatus.PROCESSED,
        "RuntimeError",
    )


def _result_with(*changes: ChangeDto) -> ClassificationResultDto:
    return replace(_result(), changes=changes)


def _create_from(sequence: int, ordinal: int = 0) -> ChangeDto:
    line = UtteranceDto(SEGMENT, sequence, "금요일이요", None)
    return ChangeDto(
        output_ordinal=ordinal,
        operation=Operation.CREATE,
        target=None,
        kind=ProposalKind.DECISION,
        content="금요일에 배포한다",
        citations=(CitationDto(line, CitationRole.SUPPORTS),),
    )


def _asked_snapshot() -> LiveSnapshotDto:
    return replace(
        _snapshot(from_sequence=2, to_sequence=2),
        window=(UtteranceDto(SEGMENT, 1, "배포는 언제 할까요?", None),),
        context_from_sequence=1,
    )


class _Judge(PropositionJudge):
    def __init__(self, score: float | None) -> None:
        self.score_value = score
        self.calls: list[tuple[dict[str, object], tuple[str, ...]]] = []
        self.questions: list[JudgeQuestion] = []

    async def score(self, state, questions):  # type: ignore[no-untyped-def]
        self.calls.append((dict(state), tuple(q.key for q in questions)))
        self.questions.extend(questions)
        if self.score_value is None:
            raise JudgeUnavailableError("timeout")
        return {q.key: self.score_value for q in questions}


async def test_물음_바로_뒤의_대답을_옮긴_새_명제는_보내기_전에_버립니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)
    runs = _ScriptedRuns(
        snapshots=[_asked_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )
    source = FakeLiveSource(
        (MeetingDiscoveryDto(NOTE, False, 2, None),),
        {
            NOTE: SegmentPageDto(
                NOTE, False, None, (CommittedSegmentDto(SEGMENT, 2, FULL_LINE, NOW),)
            )
        },
    )
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)})

    report = await _service(
        source=source,
        runs=runs,
        writer=writer,
        repository=repository,
        classifier=FakeContextClassifier(_result_with(_create_from(2))),
    ).tick()

    sent = writer.calls[0][1]
    assert (sent.changes, [d.reason for d in sent.drops]) == ((), [DropReason.SCREENED_ANSWER])
    assert report.notes[0].screened_answers == 1


@pytest.mark.parametrize(("score", "kept"), [(0.9, 1), (0.2, 0)])
async def test_판정자가_문턱_아래로_본_새_명제만_버립니다(score: float, kept: int) -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)
    judge = _Judge(score)

    report = await _service(
        writer=writer,
        classifier=FakeContextClassifier(_result_with(_create_from(1))),
        judge=judge,
    ).tick()

    assert len(writer.calls[0][1].changes) == kept
    assert report.notes[0].screened_judge == 1 - kept
    assert judge.calls[0][1] == ("p0",)


def _truncating_service(writer: FakeApplyRequestWriter) -> LiveDispatchService:
    """물음 상한이 1 인데 새 명제가 둘이고, 판정자는 물은 것을 전부 버립니다."""
    return _service(
        writer=writer,
        classifier=FakeContextClassifier(_result_with(_create_from(1, 0), _create_from(1, 1))),
        judge=_Judge(0.0),
        judgement=JUDGEMENT.model_copy(update={"max_questions_per_call": 1}),
    )


async def test_물음_상한을_넘은_새_명제는_묻지_않고_통과시킵니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)

    await _truncating_service(writer).tick()

    assert len(writer.calls[0][1].changes) == 1


async def test_물음_상한에_잘린_수를_보고합니다() -> None:
    report = await _truncating_service(FakeApplyRequestWriter(PAYLOAD)).tick()

    assert report.notes[0].judge_truncated == 1


async def test_판정_물음은_새_명제_종류의_기준으로_묻습니다() -> None:
    judge = _Judge(0.9)

    await _service(
        classifier=FakeContextClassifier(_result_with(_create_from(1))), judge=judge
    ).tick()

    decision = JUDGEMENT.criteria[ProposalKind.DECISION]
    assert (judge.questions[0].holds, judge.questions[0].not_holds) == (
        decision.holds,
        decision.not_holds,
    )


async def test_기준이_없는_종류의_새_명제는_묻지_않고_통과시킵니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)
    judge = _Judge(0.0)

    await _service(
        writer=writer,
        classifier=FakeContextClassifier(_result_with(_create_from(1))),
        judge=judge,
        judgement=JUDGEMENT.model_copy(update={"criteria": {}}),
    ).tick()

    assert (len(writer.calls[0][1].changes), judge.calls) == (1, [])


async def test_판정자가_답하지_못하면_새_명제는_전부_통과합니다() -> None:
    writer = FakeApplyRequestWriter(PAYLOAD)

    report = await _service(
        writer=writer,
        classifier=FakeContextClassifier(_result_with(_create_from(1))),
        judge=_Judge(None),
    ).tick()

    assert len(writer.calls[0][1].changes) == 1
    assert (report.notes[0].judge_error_type, report.notes[0].attempt_status) == (
        "timeout",
        AttemptStatus.PROCESSED,
    )


async def test_lane_을_세우다_실패해도_시도는_먼저_닫혀_있습니다() -> None:
    """lane 만 서고 시도가 열린 채 남으면 막힌 lane 이라 아무도 회수하지 않습니다."""

    class _BlockFails(FakeLiveProgresses):
        async def update_lane_blocked(
            self, note_id: Tsid, *, status: LaneStatus, failure: str
        ) -> LiveProgressDto:
            raise RuntimeError("db")

    repository = _BlockFails()
    runs = _ScriptedRuns(snapshots=[LiveContractError("shape")])

    await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert repository.find(RUN).status is AttemptStatus.FAILED  # type: ignore[union-attr]


async def test_서버가_받지_못한_시도는_배달_횟수에_들지_않습니다() -> None:
    """서버 배포 창의 5xx 가 배달로 세이면 멀쩡한 배치가 대기 칸으로 밀립니다. 전사 읽기 실패는
    처음부터 안 셌습니다 — 같은 규칙입니다."""
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(
        snapshots=[LiveRetryableError("503"), _snapshot()],
        applies=[ApplyResultDto(ApplyStatus.APPLIED)],
    )
    service = _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN, RUN_2))

    await service.tick()
    await service.tick()

    assert repository.find(RUN_2).delivery_count == 1  # type: ignore[union-attr]


async def test_모델이_다시_하라고_한_실패는_배달_횟수에_듭니다() -> None:
    """모델이 계속 5xx 를 내면 배달 상한에 닿아 대기 칸으로 가야 합니다. 안 세면 1초마다 모델을 다시 부릅니다."""
    repository = FakeLiveProgresses()
    runs = _ScriptedRuns(snapshots=[_snapshot(), _snapshot()])
    classifier = _ScriptedClassifier(
        [LiveModelRetryableError("500"), LiveModelRetryableError("500")]
    )
    service = _service(
        runs=runs, classifier=classifier, repository=repository, run_keys=_RunKeys(RUN, RUN_2)
    )

    await service.tick()
    await service.tick()

    assert repository.find(RUN_2).delivery_count == 2  # type: ignore[union-attr]


async def test_전사를_들다_난_계약_밖_ValueError_는_lane_을_세우지_않습니다() -> None:
    """세운 lane 은 사람이 풀어야 합니다. 계약 검사가 아닌 실패는 그 회의의 오류로 보고 다음 tick 이 다시 봅니다."""
    repository = FakeLiveProgresses()

    class _Broken(FakeLiveSource):
        async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
            raise ValueError("버그")

    report = await _service(source=_Broken((_discovery(),)), repository=repository).tick()

    assert (report.notes[0].error_type, repository.progress.get(NOTE)) == ("ValueError", None)
