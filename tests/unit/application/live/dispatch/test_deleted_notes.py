# ruff: noqa: F403, F405, I001
"""지운 노트의 404 — 표식이 있으면 다시 정리하고 보고에 싣습니다 (APP-711)."""

from tests.doubles.ports import Deleted
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *


async def test_표식이_있는_404는_다시_정리하고_지운_노트로_보고합니다() -> None:
    deleted = Deleted(NOTE)

    report = await _service(
        source=_FailingSource(LiveSnapshotStoppedError("404")), deleted_notes=deleted
    ).tick()

    assert deleted.checked == [NOTE]
    [note] = report.notes
    assert (note.lane_status, note.note_deleted) == (LaneStatus.STOPPED_NOT_FOUND, True)


async def test_표식이_없는_404는_지운_노트로_보고하지_않습니다() -> None:
    deleted = Deleted()

    report = await _service(
        source=_FailingSource(LiveSnapshotStoppedError("404")), deleted_notes=deleted
    ).tick()

    assert deleted.checked == [NOTE]
    assert report.notes[0].note_deleted is False


async def test_404가_아닌_차단은_표식을_묻지_않습니다() -> None:
    deleted = Deleted(NOTE)

    await _service(source=_FailingSource(LiveAuthError("auth")), deleted_notes=deleted).tick()

    assert deleted.checked == []
