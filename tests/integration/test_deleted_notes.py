"""지운 노트의 ai 행 정리 — 실제 Postgres.

**남의 노트 행이 그대로인지가 절반입니다.** 조건 하나를 빠뜨리면 표 전체가 비고, 그것은
지운 노트가 남는 것보다 나쁩니다.
"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from tests.doubles.database import database_for

NOTE = "0K9GVJT2C4Q2A"
OTHER = "0K9GVJT2C4Q2B"
DELETED_AT = datetime(2026, 9, 29, 1, 0, tzinfo=UTC)
_VECTOR = "[" + ",".join(["0"] * 1536) + "]"
_TABLES = (
    "live_context_progress",
    "live_context_attempts",
    "transcript_units",
    "transcript_unit_segments",
    "candidate_index",
    "transcript_embeddings",
    "meeting_analysis_runs",
    "relation_events",
    "agenda_index",
    "agenda_settle_progress",
    "meeting_record_index",
)


def _request(note: str) -> str:
    return f"R{note[1:]}"


def _seed(url: str, note: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        params = {"n": note, "r": _request(note), "run": f"U{note[1:]}", "v": _VECTOR}
        conn.execute(text("INSERT INTO live_context_progress (note_id) VALUES (:n)"), params)
        conn.execute(
            text(
                "INSERT INTO live_context_attempts"
                " (run_key, note_id, from_sequence, to_sequence, status, failure)"
                " VALUES (:run, :n, 0, 1, 'FAILED', 'TimeoutError')"
            ),
            params,
        )
        unit = conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text)"
                " VALUES (:n, 'CHUNK', 't') RETURNING id"
            ),
            params,
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO transcript_unit_segments (unit_id, ordinal, segment_id, text)"
                " VALUES (:u, 1, :n, 't')"
            ),
            {**params, "u": unit},
        )
        conn.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, content, created_sequence)"
                " VALUES (:run, :n, 'c', 1)"
            ),
            params,
        )
        conn.execute(
            text(
                "INSERT INTO transcript_embeddings (note_id, chunk_index, text, start_ms, embedding)"
                " VALUES (:n, 0, 't', 0, CAST(:v AS vector))"
            ),
            params,
        )
        conn.execute(
            text(
                "INSERT INTO relation_events"
                " (note_id, seq, type, source_proposal_id, target_proposal_id, kind, actor, payload)"
                " VALUES (:n, 0, 'ASSERTED', 'P1', 'P2', 'supports', 'AI', '{}')"
            ),
            params,
        )
        conn.execute(
            text("INSERT INTO agenda_index (agenda_id, note_id, title) VALUES (:g, :n, '예산')"),
            {**params, "g": f"G{note[1:]}"},
        )
        conn.execute(text("INSERT INTO agenda_settle_progress (note_id) VALUES (:n)"), params)
        conn.execute(
            text(
                "INSERT INTO meeting_record_index (project_id, item_id, note_id, revision, content)"
                " VALUES ('0K9GVJT2C4Q3A', :m, :n, 1, '회의록에만 남긴 결정')"
            ),
            {**params, "m": f"M{note[1:]}"},
        )
        conn.execute(
            text(
                "INSERT INTO meeting_analysis_runs"
                " (request_id, run_id, input_version, requested, callback_url, snapshot,"
                " status, results)"
                " VALUES (:r, :run, 'v', '[]', 'http://s', :s, 'SUCCEEDED', '{}')"
            ),
            {**params, "s": json.dumps({"inputs": {"note_id": note}}).encode()},
        )
    engine.dispose()


def _counts(url: str, note: str) -> dict[str, int]:
    engine = create_engine(url)
    with engine.begin() as conn:
        counts = {
            table: conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE {_where(table)}"),  # noqa: S608
                {"n": note, "r": _request(note)},
            ).scalar_one()
            for table in _TABLES
        }
    engine.dispose()
    return counts


def _where(table: str) -> str:
    if table == "meeting_analysis_runs":
        return "request_id = :r"
    if table == "transcript_unit_segments":
        return "segment_id = :n"
    return "note_id = :n"


def _truncate(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(_TABLES)}, deleted_notes, checkpoints CASCADE"))
    engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    """뒤에서도 비웁니다. 원장에 행이 남으면 마이그레이션 시험의 downgrade 가 거부됩니다."""
    _truncate(schema)
    _seed(schema, NOTE)
    _seed(schema, OTHER)
    yield schema
    _truncate(schema)


@pytest.fixture
def notes(empty: str) -> Iterator[DeletedNoteDao]:
    database = database_for(empty)
    yield DeletedNoteDao(database)
    database.engine.dispose()


def _deletion(ids: tuple[str, ...] | None = (_request(NOTE),)) -> NoteDeletionDto:
    return NoteDeletionDto(parse_tsid(NOTE), DELETED_AT, ids)


async def test_그_노트의_행만_모두_지웁니다(notes: DeletedNoteDao, empty: str) -> None:
    rows = await notes.delete_by_note(_deletion())

    assert _counts(empty, NOTE) == dict.fromkeys(_TABLES, 0)
    assert _counts(empty, OTHER) == dict.fromkeys(_TABLES, 1)
    assert rows == 10, "cascade 로 지워진 조각은 세지 않습니다"


async def test_두_번_받아도_같습니다(notes: DeletedNoteDao, empty: str) -> None:
    await notes.delete_by_note(_deletion())

    assert await notes.delete_by_note(_deletion()) == 0
    assert _counts(empty, NOTE) == dict.fromkeys(_TABLES, 0)
    assert _counts(empty, OTHER) == dict.fromkeys(_TABLES, 1)


async def test_목록이_잘렸으면_보관된_입력의_note_id로_분석_실행을_찾습니다(
    notes: DeletedNoteDao, empty: str
) -> None:
    await notes.delete_by_note(_deletion(None))

    assert _counts(empty, NOTE)["meeting_analysis_runs"] == 0
    assert _counts(empty, OTHER)["meeting_analysis_runs"] == 1


async def test_표식이_없으면_다시_정리하지_않습니다(notes: DeletedNoteDao, empty: str) -> None:
    assert await notes.delete_if_marked(parse_tsid(NOTE)) is False
    assert _counts(empty, NOTE) == dict.fromkeys(_TABLES, 1)


async def test_표식이_있으면_되살아난_행을_다시_지웁니다(notes: DeletedNoteDao, empty: str) -> None:
    await notes.delete_by_note(_deletion())
    engine = create_engine(empty)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO live_context_progress (note_id) VALUES (:n)"), {"n": NOTE})
    engine.dispose()

    assert await notes.delete_if_marked(parse_tsid(NOTE)) is True
    assert _counts(empty, NOTE)["live_context_progress"] == 0
    assert _counts(empty, OTHER) == dict.fromkeys(_TABLES, 1)


async def test_안전망이_최근_표식_노트의_되살아난_행을_모두_다시_지웁니다(
    notes: DeletedNoteDao, empty: str
) -> None:
    """늦게 도착한 피드 쓰기·분석 접수가 삭제 뒤에 행을 되살린 판입니다."""
    await notes.delete_by_note(_deletion())
    _seed(empty, NOTE)

    swept = await notes.delete_recently_marked(since=DELETED_AT - timedelta(hours=1))

    assert swept == {parse_tsid(NOTE): 10}
    assert _counts(empty, NOTE) == dict.fromkeys(_TABLES, 0)
    assert _counts(empty, OTHER) == dict.fromkeys(_TABLES, 1)


async def test_안전망은_오래된_표식을_보지_않습니다(notes: DeletedNoteDao, empty: str) -> None:
    await notes.delete_by_note(_deletion())
    _seed(empty, NOTE)

    assert await notes.delete_recently_marked(since=DELETED_AT + timedelta(hours=1)) == {}
    assert _counts(empty, NOTE) == dict.fromkeys(_TABLES, 1)


async def test_최근에_지운_노트가_없으면_분석_실행의_본문을_풀지_않습니다(
    notes: DeletedNoteDao, empty: str
) -> None:
    """청소는 5분마다 모든 태스크에서 돕니다. 본문을 풀면 실행 행 수 × 전사 길이만큼 DB 를 씁니다."""
    statements: list[str] = []
    engine = notes.database.engine

    def record(*args: Any) -> None:
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", record)
    try:
        await notes.delete_recently_marked(since=DELETED_AT)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert not [sql for sql in statements if "convert_from" in sql]


def _checkpoint(url: str, thread_id: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, checkpoint, metadata)"
                " VALUES (:t, '', 'c1', '{}'::jsonb, '{}'::jsonb)"
            ),
            {"t": thread_id},
        )
    engine.dispose()


def _threads(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.begin() as conn:
        rows = {r[0] for r in conn.execute(text("SELECT thread_id FROM checkpoints"))}
    engine.dispose()
    return rows


async def test_회의_중_연결_thread_의_checkpoint_도_같이_지웁니다(
    notes: DeletedNoteDao, empty: str
) -> None:
    """안건 제목과 적용 전 결과가 들어 있어 노트를 지우면 남기지 않습니다."""
    for thread in (f"{NOTE}:agenda", f"{NOTE}:relation", f"{OTHER}:agenda"):
        _checkpoint(empty, thread)
    await notes.delete_by_note(_deletion())

    assert _threads(empty) == {f"{OTHER}:agenda"}


async def test_안전망은_checkpoint_만_되살아난_노트도_지웁니다(
    notes: DeletedNoteDao, empty: str
) -> None:
    """지우는 사이 돌던 연결 실행이 checkpoint 만 다시 쓴 노트입니다. 다른 행이 없어도 지워야 합니다."""
    await notes.delete_by_note(_deletion())
    _checkpoint(empty, f"{NOTE}:relation")

    swept = await notes.delete_recently_marked(since=DELETED_AT - timedelta(hours=1))

    assert (_threads(empty), swept) == (set(), {parse_tsid(NOTE): 1})
