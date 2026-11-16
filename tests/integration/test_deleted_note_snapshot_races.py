"""실제 advisory lock 대기를 관찰하여 삭제와 보관의 양방향 경합을 검증합니다."""

from threading import Event
from time import monotonic
from typing import Any

import anyio
import pytest
from sqlalchemy import event, text

from heymoa.application.dto.meeting_analysis.run import MeetingNoteDeletedError
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from tests.doubles.deletion_snapshots import (
    NOTE,
    SURVIVOR,
    deletion,
    job,
    remaining,
    snapshot_database,
)

__all__ = ["snapshot_database"]


async def _wait_for_lock(database: TransactionRunner) -> bool:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        with database.engine.connect() as connection:
            waiting = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
                )
            )
        if waiting:
            return True
        await anyio.sleep(0.01)
    return False


@pytest.mark.parametrize("first", ["save", "delete"])
async def test_삭제와_참조_보관은_먼저_잠근_작업_뒤에_서고_삭제_참조를_남기지_않습니다(
    snapshot_database: TransactionRunner,
    first: str,
) -> None:
    database = snapshot_database
    paused, release = Event(), Event()
    results: dict[str, Any] = {}
    statement = (
        "INSERT INTO meeting_analysis_runs" if first == "save" else "INSERT INTO deleted_notes"
    )

    def pause(*args: Any) -> None:
        if args[2].startswith(statement):
            paused.set()
            if not release.wait(10):
                raise TimeoutError("삭제 경합 시험 장벽을 풀지 않았습니다")

    async def save() -> None:
        try:
            await MeetingAnalysisRunDao(database).get_or_create(job(SURVIVOR, 50, (NOTE,)))
            results["save"] = "accepted"
        except MeetingNoteDeletedError:
            results["save"] = "deleted"

    async def delete() -> None:
        results["removed"] = await DeletedNoteDao(database).delete_by_note(deletion())

    event.listen(database.engine, "before_cursor_execute", pause)
    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(save if first == "save" else delete)
            reached = await anyio.to_thread.run_sync(lambda: paused.wait(3))
            tasks.start_soon(delete if first == "save" else save)
            try:
                blocked = await _wait_for_lock(database)
            finally:
                release.set()
    finally:
        release.set()
        event.remove(database.engine, "before_cursor_execute", pause)

    assert (reached, blocked, results, remaining(database)) == (
        True,
        True,
        {"save": "accepted", "removed": 1}
        if first == "save"
        else {"save": "deleted", "removed": 0},
        set(),
    )
