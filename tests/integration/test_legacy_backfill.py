"""배포 교체 창의 legacy 쓰기를 기동이 따라잡는가 — 실제 Postgres.

**마이그레이션의 복사만으로는 부족합니다.** 복사가 끝난 뒤에도 기존 컨테이너는 교체될
때까지 `transcript_embeddings` 에 계속 씁니다. 그 행들은 새 표에 영영 안 오고, 그 회의가
채팅 검색에서 통째로 빕니다.

옛 표는 이 릴리스에서 살아 있으므로 기동 시점 델타가 교체 창이 아무리 길어도 간극을
닫습니다 (`persistence.md`: 파생 색인 파이프라인은 재실행 가능해야 합니다).
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search.legacy import copy_legacy_chunks
from tests.factories.policies import POOL

NOTE = "0HZX2K7M9Q4AF"
VECTOR = str([0.1] * 1536)


def _write_legacy(url: str, *chunks: tuple[int, str]) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM transcript_embeddings WHERE note_id = :n"), {"n": NOTE})
        for index, body in chunks:
            conn.execute(
                text(
                    "INSERT INTO transcript_embeddings"
                    " (note_id, chunk_index, text, start_ms, embedding)"
                    " VALUES (:n, :c, :t, 0, :e)"
                ),
                {"n": NOTE, "c": index, "t": body, "e": VECTOR},
            )
    engine.dispose()


def _write_unit(url: str, body: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text, metadata)"
                " VALUES (:n, 'CHUNK', :t, jsonb_build_object('chunk_index', 0, 'start_ms', 0))"
            ),
            {"n": NOTE, "t": body},
        )
    engine.dispose()


def _write_copied_unit(url: str, body: str) -> None:
    """마이그레이션이나 앞선 기동이 옛 표에서 옮겨 온 행입니다 — 표식이 붙습니다."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text, metadata)"
                " VALUES (:n, 'CHUNK', :t, jsonb_build_object('chunk_index', 0,"
                " 'start_ms', 0, 'legacy', true))"
            ),
            {"n": NOTE, "t": body},
        )
    engine.dispose()


def _chunks(url: str) -> list[str]:
    engine = create_engine(url)
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT text FROM transcript_units WHERE kind = 'CHUNK'"
                    " ORDER BY CAST(metadata->>'chunk_index' AS int)"
                )
            )
            .scalars()
            .all()
        )
    engine.dispose()
    return list(rows)


async def _copy(url: str) -> int:
    engine = create_async_engine(url, POOL)
    try:
        return await copy_legacy_chunks(create_session_factory(engine))
    finally:
        await engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        conn.execute(text("TRUNCATE transcript_embeddings"))
    engine.dispose()
    yield schema


async def test_교체_창에_옛_앱이_쓴_행을_따라잡습니다(empty: str) -> None:
    """마이그레이션이 복사를 끝낸 뒤 옛 컨테이너가 다시 색인한 회의입니다."""
    _write_unit(empty, "마이그레이션이 옮긴 옛 조각")
    _write_legacy(empty, (0, "교체 전에 다시 색인한 조각"))

    await _copy(empty)

    assert _chunks(empty) == ["교체 전에 다시 색인한 조각"]


async def test_두_번_돌려도_한_벌입니다(empty: str) -> None:
    """기동마다 도는 자리라 멱등이 아니면 재기동이 행을 불립니다."""
    _write_legacy(empty, (0, "옛 조각"), (1, "옛 조각 둘"))

    await _copy(empty)
    await _copy(empty)

    assert _chunks(empty) == ["옛 조각", "옛 조각 둘"]


async def test_옮길_것이_없으면_아무것도_안_합니다(empty: str) -> None:
    _write_legacy(empty, (0, "옛 조각"))
    await _copy(empty)

    assert await _copy(empty) == 0


async def test_새_앱이_다시_색인한_회의는_옛_행이_안_되살아납니다(empty: str) -> None:
    """**옛 표는 교체 뒤 얼어 있습니다.** 그것을 최신으로 보면 새 결과를 덮습니다."""
    _write_legacy(empty, (0, "옛 조각"))
    _write_unit(empty, "새 앱이 다시 자른 조각")

    await _copy(empty)

    assert _chunks(empty) == ["새 앱이 다시 자른 조각"]


async def test_옛_앱이_지운_회의의_복사본을_같이_지웁니다(empty: str) -> None:
    """**삭제는 옛 표를 출발점으로 못 봅니다.**

    옛 앱이 빈 전사로 다시 색인하면 그 회의의 legacy 행이 통째로 사라집니다. 옛 표에서
    시작하는 델타는 그 회의를 아예 못 보고, 새 표에는 옛 본문이 잔존합니다.
    """
    _write_copied_unit(empty, "옛 앱이 지운 회의의 잔존 조각")

    await _copy(empty)

    assert _chunks(empty) == []


async def test_새_앱이_자른_조각은_안_지웁니다(empty: str) -> None:
    """**표식이 없는 CHUNK 는 새 앱 것입니다.** legacy 에 그 회의가 없는 것이 정상입니다."""
    _write_unit(empty, "새 앱이 자른 조각")

    await _copy(empty)

    assert _chunks(empty) == ["새 앱이 자른 조각"]


async def test_옛_표가_없으면_조용히_지나갑니다(empty: str) -> None:
    """**후속 배포가 표를 지웁니다.** 그때 이 경로가 기동을 막으면 안 됩니다."""
    engine = create_engine(empty)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE transcript_embeddings RENAME TO transcript_embeddings_x"))
    engine.dispose()
    try:
        copied = await _copy(empty)
    finally:
        engine = create_engine(empty)
        with engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE transcript_embeddings_x RENAME TO transcript_embeddings")
            )
        engine.dispose()

    assert copied == 0
