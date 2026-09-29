# ruff: noqa: F403, F405, I001
import logging

from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from heymoa.domain.value_objects.live_batching import BatchGate
from tests.doubles.live_events import FakeLiveEvents


async def test_처리한_note의_gate와_구간과_단계_시간을_보고합니다() -> None:
    report = await _service(monotonic=_Monotonic(*(value / 1000 for value in range(20)))).tick()

    assert len(report.notes) == 1
    note = report.notes[0]
    assert (note.note_id, note.run_key) == (NOTE, RUN)
    assert (note.from_sequence, note.to_sequence) == (1, 1)
    assert note.gate is BatchGate.TOKEN
    assert note.attempt_status is AttemptStatus.PROCESSED
    assert note.lock_missed is False
    assert note.error_type is None
    assert note.timings.batch_wait_ms == 0
    assert note.timings.segments_fetch_ms == 1
    assert note.timings.snapshot_ms == 1
    assert note.timings.model_ms == 1
    assert note.timings.payload_prepare_ms == 1
    assert note.timings.apply_ms == 1
    assert note.timings.unit_record_ms == 1
    assert note.timings.index_ms == 1
    assert note.timings.judge_ms == 1
    assert note.timings.recovery_ms is None
    assert note.timings.total_ms == 19


async def test_note_예외_본문을_로그에_남기지_않고_종류만_보고합니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = _ScriptedSource((_discovery(),), {NOTE: RuntimeError("private transcript")})

    with caplog.at_level(logging.ERROR):
        report = await _service(source=source).tick()

    assert "private transcript" not in caplog.text
    assert report.notes[0].error_type == "RuntimeError"


@pytest.mark.parametrize(
    "error",
    [LiveRetryableError("private transcript"), LiveContractError("private transcript")],
)
async def test_discovery_예외_본문을_로그에_남기지_않는다(
    error: BaseException,
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = _ScriptedSource(discovery_error=error)

    with caplog.at_level(logging.WARNING):
        await _service(source=source).tick()

    assert "private transcript" not in caplog.text


async def test_segment_contract_block을_lane과_같이_보고합니다() -> None:
    repository = FakeLiveProgressRepository()
    source = _ScriptedSource((_discovery(),), {NOTE: LiveContractError("private transcript")})

    report = await _service(source=source, repository=repository).tick()

    assert repository.progress[NOTE].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert report.notes[0].lane_status is LaneStatus.BLOCKED_CONTRACT
    assert report.notes[0].error_type == "LiveContractError"


async def test_apply_실패_본문은_로그에_남되_지표_유형으로는_승격하지_않습니다() -> None:
    """서버 문구에 전사 본문이 올 수 있어 관측은 목록에 있는 유형만 싣습니다."""
    repository = FakeLiveProgressRepository()
    runs = _ScriptedRuns(
        snapshots=[_snapshot()],
        applies=[ApplyResult(ApplyStatus.REJECTED_INVALID, "private transcript payload")],
    )

    report = await _service(runs=runs, repository=repository, run_keys=_RunKeys(RUN)).tick()

    assert repository.find(RUN).failure == "private transcript payload"  # type: ignore[union-attr]
    assert report.notes[0].attempt_status is AttemptStatus.FAILED
    assert observable(report.notes[0].error_type) is None


def observable(value: str | None) -> str | None:
    from heymoa.application.services.live_dispatch.reports import observable_error_type

    return observable_error_type(value)


async def test_서버_목록이_성공해도_스트림_목록의_같은_실패는_한_번만_냅니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """두 목록이 접기 상태를 나눠 쓰면 서버 성공이 스트림 실패의 접기를 매 tick 풉니다."""

    class _BrokenStream(FakeLiveEvents):
        async def pending_note_ids(self) -> tuple[Tsid, ...]:
            raise ConnectionError("valkey")

    service = _service()
    service._deps = replace(service._deps, events=_BrokenStream())  # noqa: SLF001

    with caplog.at_level(logging.WARNING):
        await service.tick()
        await service.tick()

    assert sum("다시 넣은 전사의 회의 목록" in r.getMessage() for r in caplog.records) == 1


async def test_시도를_연_때부터_서버_적용이_끝날_때까지를_잽니다() -> None:
    """시도 열기·스냅샷·색인·분류·판정·요청 조립·적용 여섯 구간이 각 1ms 입니다."""
    report = await _service(monotonic=_Monotonic(*(value / 1000 for value in range(20)))).tick()

    assert report.notes[0].timings.until_applied_ms == 13


async def test_적용까지_못_간_시도는_적용까지의_시간을_비웁니다() -> None:
    runs = _ScriptedRuns(snapshots=[RuntimeError("snapshot")], applies=[])

    report = await _service(runs=runs, run_keys=_RunKeys(RUN)).tick()

    assert report.notes[0].timings.until_applied_ms is None
