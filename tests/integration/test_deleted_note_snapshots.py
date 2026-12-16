"""살아 있는 회의의 입력에 복사된 삭제 회의도 남기지 않습니다."""

from datetime import timedelta
from time import perf_counter

import pytest
from sqlalchemy import insert, text

from heymoa.application.dto.meeting_analysis.run import MeetingNoteDeletedError
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.records import MeetingRunRecord
from tests.doubles.deletion_snapshots import (
    DELETED_AT,
    NOTE,
    SURVIVOR,
    UNRELATED,
    deletion,
    job,
    remaining,
    snapshot_database,
)

__all__ = ["snapshot_database"]


@pytest.mark.parametrize("ids", [(), None, (str(job(NOTE, 1).request_id),)])
async def test_빈_잘린_정상_요청목록_모두_소유와_참조_실행을_지우고_무관_실행은_보존합니다(
    snapshot_database: TransactionRunner,
    ids: tuple[str, ...] | None,
) -> None:
    database = snapshot_database
    runs = MeetingAnalysisRunDao(database)
    for request in (
        job(NOTE, 1),
        job(SURVIVOR, 2, (UNRELATED, NOTE, NOTE)),
        job(SURVIVOR, 3),
        job(UNRELATED, 4, (SURVIVOR,)),
    ):
        await runs.get_or_create(request)
    with database.engine.begin() as connection:
        connection.execute(
            text("UPDATE meeting_analysis_runs SET accepted_at = :old"),
            {"old": DELETED_AT - timedelta(days=10)},
        )
        connection.execute(
            text(
                "INSERT INTO project_knowledge_index (project_id, item_id, revision, kind, content, evidence)"
                " VALUES ('0000000000001', '0000000000002', 1, 'DECISION', '보존할 결정', '{}')"
            )
        )
    notes = DeletedNoteDao(database)

    removed = await notes.delete_by_note(deletion(ids))
    repeated = await notes.delete_by_note(deletion(ids))
    with database.engine.connect() as connection:
        items = connection.scalar(text("SELECT count(*) FROM project_knowledge_index"))

    assert (removed, repeated, remaining(database), items) == (
        2,
        0,
        {str(job(SURVIVOR, 3).request_id), str(job(UNRELATED, 4).request_id)},
        1,
    )


@pytest.mark.parametrize("existing", [False, True])
async def test_참조_회의의_삭제_표식이_있으면_새_접수와_기존_접수_재진입을_거절합니다(
    snapshot_database: TransactionRunner,
    existing: bool,
) -> None:
    database = snapshot_database
    request = job(SURVIVOR, 10, (UNRELATED, NOTE))
    runs = MeetingAnalysisRunDao(database)
    if existing:
        await runs.get_or_create(request)
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO deleted_notes (note_id, deleted_at, purged_at) VALUES (:note, :deleted, now())"
            ),
            {"note": str(NOTE), "deleted": DELETED_AT},
        )

    with pytest.raises(MeetingNoteDeletedError):
        await runs.get_or_create(request)

    assert remaining(database) == ({str(request.request_id)} if existing else set())


async def test_늦은_참조_스냅샷은_안전망으로_제거하고_무관_실행은_보존합니다(
    snapshot_database: TransactionRunner,
) -> None:
    database = snapshot_database
    runs = MeetingAnalysisRunDao(database)
    copied = job(SURVIVOR, 20, (NOTE,))
    await runs.get_or_create(copied)
    with database.engine.connect() as connection:
        saved = dict(
            connection.execute(
                text("SELECT * FROM meeting_analysis_runs WHERE request_id = :request"),
                {"request": str(copied.request_id)},
            )
            .mappings()
            .one()
        )
    await DeletedNoteDao(database).delete_by_note(deletion())
    # 옛 프로세스가 삭제 뒤 남긴 보관본을 실제 바이트 그대로 되살립니다.
    with database.engine.begin() as connection:
        connection.execute(insert(MeetingRunRecord).values(**saved))
    await runs.get_or_create(job(UNRELATED, 21))

    swept = await DeletedNoteDao(database).delete_recently_marked(
        since=DELETED_AT - timedelta(hours=1)
    )

    assert (remaining(database), sum(swept.values())) == ({str(job(UNRELATED, 21).request_id)}, 1)


async def test_참조_스냅샷_천_개를_일초_안에_지웁니다(snapshot_database: TransactionRunner) -> None:
    database = snapshot_database
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job(SURVIVOR, 30, (NOTE,)))
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO meeting_analysis_runs"
                " (request_id, run_id, input_version, requested, callback_url, snapshot, status, results)"
                " SELECT lpad(n::text, 13, '0'), lpad((n+10000)::text, 13, '0'),"
                " input_version, requested, callback_url, snapshot, status, results"
                " FROM meeting_analysis_runs CROSS JOIN generate_series(1000, 1998) AS n"
            )
        )
    started = perf_counter()
    removed = await DeletedNoteDao(database).delete_by_note(deletion())
    elapsed = perf_counter() - started
    print(f"참조 스냅샷1000개 삭제: {elapsed:.4f}s")

    assert (removed, remaining(database), elapsed < 1) == (1000, set(), True)
