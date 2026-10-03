"""회의들이 한 tick 안에서 어떻게 같이 도는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging

import anyio

from heymoa.application.dto.live.dispatch import LiveNoteStateDto

OTHER = parse_tsid("0K9GVJT2C4Q2B")


def _two_meetings() -> FakeLiveSource:
    return FakeLiveSource(
        (
            _discovery(),
            MeetingDiscoveryDto(OTHER, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: _page(), OTHER: _page_for(OTHER)},
    )


def _two_runs() -> _ScriptedRuns:
    return _ScriptedRuns(
        snapshots=[_snapshot(), _snapshot_for(OTHER)],
        applies=[ApplyResultDto(ApplyStatus.APPLIED), ApplyResultDto(ApplyStatus.APPLIED)],
    )


async def test_회의_둘은_서로를_기다리지_않고_같이_돕니다() -> None:
    """직렬로 되돌리면 첫 회의가 둘째를 기다리다 바깥 마감에 걸립니다."""
    arrived: list[str] = []
    both = anyio.Event()

    class _Barrier(FakeContextClassifier):
        async def classify(
            self, snapshot: LiveSnapshotDto, *, run_key: str
        ) -> ClassificationResultDto:
            arrived.append(run_key)
            if len(arrived) == 2:
                both.set()
            await both.wait()
            return self.result

    service = _service(
        source=_two_meetings(),
        classifier=_Barrier(_result()),
        runs=_two_runs(),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        report = await service.tick()

    assert [note.error_type for note in report.notes] == [None, None]


async def test_동시_실행_상한을_넘은_회의는_상태를_읽기_전에_기다립니다() -> None:
    """상한은 회의 단위입니다. 줄 밖에서 먼저 읽으면 기다리는 동안 읽은 상태가 낡습니다."""
    claims: list[Tsid] = []
    observed: list[int] = []
    released = anyio.Event()

    class _WatchingRepository(FakeLiveProgresses):
        async def find_state_by_note_id(self, note_id: Tsid) -> LiveNoteStateDto:
            claims.append(note_id)
            return await super().find_state_by_note_id(note_id)

    class _Slow(FakeContextClassifier):
        async def classify(
            self, snapshot: LiveSnapshotDto, *, run_key: str
        ) -> ClassificationResultDto:
            await anyio.sleep(0.05)
            if not released.is_set():
                observed.append(len(claims))
                released.set()
            return self.result

    service = _service(
        source=_two_meetings(),
        classifier=_Slow(_result()),
        repository=_WatchingRepository(),
        max_concurrency=1,
        runs=_two_runs(),
        monotonic=_Monotonic(*range(400)),
    )

    with anyio.fail_after(5):
        await service.tick()

    assert observed == [1]


async def test_note_예외는_격리되고_다음_note는_처리됩니다() -> None:
    source = _ScriptedSource(
        (
            _discovery(),
            MeetingDiscoveryDto(OTHER, meeting_ended=False, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: RuntimeError("boom"), OTHER: _page_for(OTHER)},
    )
    runs = _ScriptedRuns(
        snapshots=[_snapshot_for(OTHER)], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )

    report = await _service(source=source, runs=runs, monotonic=_Monotonic(*range(400))).tick()

    by_note = {note.note_id: note for note in report.notes}
    assert by_note[NOTE].error_type == "RuntimeError"
    assert by_note[OTHER].attempt_status is AttemptStatus.PROCESSED


async def test_discovery_일시_실패는_WARNING이고_계약_위반만_ERROR입니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """server 배포 중 잠깐 실패하는 discovery 를 ERROR 로 올리면 배포마다 경보가 됩니다 (APP-620)."""
    with caplog.at_level(logging.WARNING):
        await _service(source=_ScriptedSource(discovery_error=LiveRetryableError("connect"))).tick()
        await _service(source=_ScriptedSource(discovery_error=LiveContractError("shape"))).tick()

    by_message = {
        record.getMessage().split(" where=")[0]: record.levelno for record in caplog.records
    }
    assert by_message["실시간 discovery 실패를 격리했습니다: error_type=LiveRetryableError"] == (
        logging.WARNING
    )
    assert (
        by_message[
            "실시간 discovery 계약 위반으로 주기를 중단했습니다: error_type=LiveContractError"
        ]
        == logging.ERROR
    )


async def test_꺼진_lane은_discovery도_저장소도_부르지_않습니다() -> None:
    source = _ScriptedSource(discovery_error=RuntimeError("must not be called"))

    report = await _service(source=source, enabled=False).tick()

    assert report == DispatchTickReport()


from heymoa.application.services.live_dispatch.reports import DispatchTickReport  # noqa: E402


def _one_malformed() -> FakeLiveSource:
    """`OTHER` 의 목록 줄은 끝났다면서 경계가 없습니다."""
    return FakeLiveSource(
        (
            _discovery(),
            MeetingDiscoveryDto(OTHER, meeting_ended=True, max_sequence=1, boundary_sequence=None),
        ),
        {NOTE: _page(), OTHER: _page_for(OTHER)},
    )


async def test_목록의_회의_하나가_어긋나도_다른_회의는_돕니다() -> None:
    """한 회의의 줄 하나로 tick 전체를 건너뛰면 모든 회의가 멈춥니다."""
    report = await _service(source=_one_malformed(), runs=_two_runs()).tick()

    assert NOTE in {note.note_id for note in report.notes if note.run_key is not None}


async def test_목록이_어긋난_회의는_전사를_직접_물어_판정합니다() -> None:
    """목록 줄을 버리고 목록이 답하지 못한 회의처럼 `/transcript` 로 봅니다."""
    source = _one_malformed()

    await _service(source=source, runs=_two_runs()).tick()

    assert OTHER in {note_id for note_id, _ in source.segment_calls}
