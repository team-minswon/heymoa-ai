"""마이그레이션이 실제 Postgres에 적용되는가. APP-69의 성공 기준 하나."""

import os
import subprocess
from pathlib import Path

import pytest
from langgraph.checkpoint.postgres.base import MIGRATIONS
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parents[2]


def _latest_revision() -> str:
    """상수로 박으면 마이그레이션을 더할 때마다 무관한 테스트가 빨개집니다."""
    names = sorted(p.name for p in (ROOT / "migrations" / "versions").glob("[0-9]*.py"))
    return names[-1].split("_", 1)[0]


def _run_alembic(url: str, *command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["uv", "run", "alembic", *command],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )


def _alembic(url: str, *command: str) -> None:
    result = _run_alembic(url, *command)
    assert result.returncode == 0, result.stderr


def test_마이그레이션이_적용되고_pgvector가_설치된다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.connect() as conn:
        installed = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    engine.dispose()

    assert installed == 1
    assert version == _latest_revision()


def test_checkpoint_표를_alembic이_공식_모양대로_만든다(migrated: str) -> None:
    """기동 때 `setup()` 이 하던 일을 마이그레이션이 합니다. 적용 번호가 공식 목록과 같아야, 공식 저장기로
    되돌렸을 때 `setup()` 이 다시 만들지 않습니다. 라이브러리가 항목을 더하면 여기서 번호가 갈라집니다."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        applied = conn.scalar(text("SELECT count(*) FROM checkpoint_migrations"))
    engine.dispose()

    assert applied == len(MIGRATIONS)


def test_되돌린_앱이_읽는_칼럼이_살아_있다(migrated: str) -> None:
    """**파괴적 마이그레이션은 앱 배포와 분리해 두 번에 나눠 올립니다** (`deploy/README.md`).

    `deploy.sh`는 컨테이너 교체보다 먼저 `alembic upgrade head`를 돌리고, 헬스체크가
    실패하면 **앱만** 되돌립니다. 같은 배포에서 칼럼을 지우면 되살아난 옛 앱이 없는
    칼럼을 읽습니다.

    지우는 것은 새 앱이 운영에서 확인된 다음 배포의 몫입니다 (APP-316). 그때 이 검사도
    같이 지웁니다.
    """
    engine = create_engine(migrated)
    with engine.connect() as conn:
        columns = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'analysis_results'"
                )
            ).fetchall()
        }
    engine.dispose()

    assert {"overview", "action_items", "insights"} <= columns
    assert "sections" in columns


def test_옛_0004가_지운_칼럼을_0005가_되살린다(migrated: str) -> None:
    """**alembic은 같은 revision을 다시 실행하지 않습니다.**

    `0004`가 한때 옛 칼럼을 drop했습니다. 그 판을 적용한 DB는 파일을 고쳐도 칼럼이 안
    돌아오고, 새 앱이 그 칼럼을 포함한 SQL을 보내면 `UndefinedColumn`으로 죽습니다.
    여기서 그 상황을 그대로 만들어 `0005`가 고치는지 봅니다.
    """
    # version 값만 과거로 바꾸기 전에 `0008` 소유 테이블도 실제로 내립니다. 안 내리면
    # 되감은 뒤 head 로 올릴 때 이미 있는 테이블을 다시 만들려다 죽습니다.
    _alembic(migrated, "downgrade", "0007")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        # 옛 칼럼은 `0002`가 NOT NULL에 기본값 없이 만들어서 채워야 들어갑니다.
        conn.execute(
            text(
                "INSERT INTO analysis_results"
                " (analysis_id, sections, overview, action_items, insights)"
                " VALUES (:id, :s, '', '', '')"
            ),
            {"id": "01JMIGRATE001", "s": '{"overview": "되살아나야 하는 값"}'},
        )
        for name in ("overview", "action_items", "insights"):
            conn.execute(text(f"ALTER TABLE analysis_results DROP COLUMN {name}"))  # noqa: S608
        conn.execute(text("UPDATE alembic_version SET version_num = '0004'"))
    engine.dispose()

    # **`head`가 아니라 `0005`까지입니다.** `0006`이 옛 모양 `sections` 행을 지워서,
    # 끝까지 올리면 되살린 값을 볼 행 자체가 남지 않습니다.
    _alembic(migrated, "upgrade", "0005")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        restored = conn.scalar(
            text("SELECT overview FROM analysis_results WHERE analysis_id = :id"),
            {"id": "01JMIGRATE001"},
        )
    engine.dispose()
    _alembic(migrated, "upgrade", "head")  # 뒤에 오는 것이 head를 전제합니다

    assert restored == "되살아나야 하는 값", "sections에서 역이관해야 합니다"


def test_0006이_옛_모양_sections_행을_지운다(migrated: str) -> None:
    """**멱등성 캐시일 뿐이라 지웁니다.** markdown 덩어리를 항목 하나로 감싸면 근거 없는
    가짜 항목이 heymoa-server에 영구 저장됩니다. 지우면 재요청이 새로 분석할 뿐입니다.
    """
    _alembic(migrated, "downgrade", "0005")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO analysis_results"
                " (analysis_id, sections, overview, action_items, insights)"
                " VALUES ('01JMIGRATE002', :old, '', '', ''),"
                "        ('01JMIGRATE003', :new, '', '', '')"
            ),
            {
                "old": '{"overview": "markdown 덩어리"}',
                "new": '{"overview": [{"content": "항목", "evidence": []}]}',
            },
        )
    engine.dispose()

    _alembic(migrated, "upgrade", "head")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        kept = conn.execute(text("SELECT analysis_id FROM analysis_results")).scalars().all()
    engine.dispose()

    assert kept == ["01JMIGRATE003"]


def test_멀쩡한_DB에서_0005는_아무것도_안_한다(migrated: str) -> None:
    """`0004`를 고친 뒤에 세운 DB에는 칼럼이 이미 있습니다. 두 번 더하면 터집니다."""
    _alembic(migrated, "downgrade", "0004")

    _alembic(migrated, "upgrade", "head")


def test_비밀번호에_퍼센트가_있어도_마이그레이션이_뜬다() -> None:
    """URL을 alembic config에 넣으면 ConfigParser가 %를 문법으로 읽어서 터집니다.

    생성된 비밀번호에 %가 들어가면 배포가 죽는 경로입니다. DB 연결까지 갈 필요는 없습니다.
    인터폴레이션 에러는 접속 시도 전에 납니다.
    """
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={
            **os.environ,
            "DATABASE_URL": "postgresql+psycopg://u:pa%40ss@127.0.0.1:1/db",
        },
        capture_output=True,
        text=True,
    )

    assert "interpolation" not in result.stderr.lower(), result.stderr


def test_표준_단위_테이블의_인덱스와_제약이_실제로_생긴다(migrated: str) -> None:
    """**넷 다 없어도 나머지 테스트는 전부 초록입니다.** 그래서 여기서 직접 봅니다.

    부분 UNIQUE는 같은 배치 구간이 두 번 들어오는 것을 막는 안전망이고, HNSW와 GIN은
    **표를 만들 때** 만들어야 하는 것입니다 — 데이터가 쌓인 뒤에 만들면 락이 걸립니다.
    """
    indexes = _indexes(migrated, "transcript_units")

    assert "uq_transcript_units_batch_range" in indexes
    assert "ix_transcript_units_range" in indexes
    assert "gin_trgm_ops" in indexes.get("ix_transcript_units_trgm", "")
    assert "hnsw" in indexes.get("ix_transcript_units_hnsw", ""), (
        "HNSW가 아니면 벡터 검색이 순차 스캔으로 떨어집니다"
    )


def test_후보_색인과_발화_근거에는_쓰이지_않는_인덱스가_없다(migrated: str) -> None:
    """APP-767. 후보는 늘 `note_id` 로 좁힌 뒤 전수 계산하고, 발화 근거는 `unit_id` 로만 읽습니다.

    HNSW 는 임베딩을 갱신할 때마다 그래프를 고치는 값만 치렀습니다(운영 idx_scan 0).
    """
    candidate = _indexes(migrated, "candidate_index")
    segments = _indexes(migrated, "transcript_unit_segments")

    assert "ix_candidate_index_trgm" not in candidate
    assert "ix_candidate_index_hnsw" not in candidate
    assert "ix_candidate_index_note" in candidate
    assert "ix_transcript_unit_segments_segment" not in segments


def test_이_배포는_옛_임베딩_테이블을_안_지운다(migrated: str) -> None:
    """**파괴적 마이그레이션은 앱 배포와 분리합니다** (`deploy/README.md`).

    `deploy.sh` 가 마이그레이션을 컨테이너 교체보다 먼저 돌리므로, 같은 배포에서 지우면
    아직 도는 옛 앱이 `UndefinedTable` 로 죽고 롤백도 못 삽니다. 코드는 이미 이 표를
    안 읽으니 한 릴리스 동안 남아 있기만 합니다.

    **되돌리는 조건:** 이 판이 운영에 올라간 것을 확인한 다음 배포에서 drop 마이그레이션을
    올리고, 그때 이 검사를 지웁니다.
    """
    engine = create_engine(migrated)
    with engine.connect() as conn:
        present = conn.scalar(
            text("SELECT to_regclass('public.transcript_embeddings') IS NOT NULL")
        )
    engine.dispose()

    assert present is True


def test_0021을_되돌리면_지운_인덱스가_원래_정의로_돌아온다(migrated: str) -> None:
    _alembic(migrated, "downgrade", "0020")
    candidate = _indexes(migrated, "candidate_index")
    segments = _indexes(migrated, "transcript_unit_segments")
    _alembic(migrated, "upgrade", "head")

    assert "gin_trgm_ops" in candidate.get("ix_candidate_index_trgm", "")
    assert "hnsw" in candidate.get("ix_candidate_index_hnsw", "")
    assert "(segment_id)" in segments.get("ix_transcript_unit_segments_segment", "")


def _indexes(url: str, table: str) -> dict[str, str]:
    engine = create_engine(url)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = :table"),
            {"table": table},
        ).fetchall()
    engine.dispose()
    return {row[0]: row[1] for row in rows}


def test_실시간_Context_진행과_시도_로그가_생긴다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.connect() as conn:
        columns = {
            (row[0], row[1])
            for row in conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_name IN ('live_context_progress', 'live_context_attempts')"
                )
            ).fetchall()
        }
        open_index = conn.scalar(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE tablename = 'live_context_attempts' "
                "AND indexname = 'ix_live_context_attempts_open'"
            )
        )
        constraints = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE conrelid IN "
                    "('live_context_progress'::regclass, 'live_context_attempts'::regclass)"
                )
            ).fetchall()
        }
    engine.dispose()

    assert {
        ("live_context_progress", "note_id"),
        ("live_context_progress", "watermark_sequence"),
        ("live_context_progress", "boundary_sequence"),
        ("live_context_progress", "lane_status"),
        ("live_context_progress", "lane_failure"),
        ("live_context_attempts", "run_key"),
        ("live_context_attempts", "note_id"),
        ("live_context_attempts", "from_sequence"),
        ("live_context_attempts", "to_sequence"),
        ("live_context_attempts", "status"),
        ("live_context_attempts", "delivery_count"),
        ("live_context_attempts", "failure"),
        ("live_context_attempts", "record"),
        ("live_context_attempts", "started_at"),
        ("live_context_attempts", "finished_at"),
        ("live_context_attempts", "next_attempt_at"),
        ("live_context_attempts", "relayed_at"),
    } <= columns
    # payload·재시도·재전송 칸은 0020 이 지웠습니다. 서버 run 이 정본이라 다시 보낼 일이 없습니다.
    assert (
        not {
            ("live_context_attempts", "payload"),
            ("live_context_attempts", "retry_count"),
            ("live_context_attempts", "republish_count"),
        }
        & columns
    )
    assert open_index is not None and "STARTED" in open_index
    assert {
        "ck_live_progress_lane_state",
        "ck_live_attempt_status",
        "ck_live_attempt_failure_by_status",
    } <= constraints


def test_0008은_ledger_data가_있으면_downgrade를_거부한다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO live_context_progress "
                "(note_id, watermark_sequence, boundary_sequence) VALUES (:note_id, 0, NULL)"
            ),
            {"note_id": "01JAAAAAAAAAA"},
        )
    engine.dispose()

    result = _run_alembic(migrated, "downgrade", "0007")

    assert result.returncode != 0
    engine = create_engine(migrated)
    with engine.begin() as conn:
        version = conn.scalar(text("SELECT version_num FROM alembic_version"))
        progress = conn.scalar(text("SELECT count(*) FROM live_context_progress"))
        conn.execute(text("DELETE FROM live_context_progress"))
    engine.dispose()
    assert version == _latest_revision()
    assert progress == 1


def test_0008은_빈_ledger에서만_downgrade된다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM live_context_attempts"))
        conn.execute(text("DELETE FROM live_context_progress"))
    engine.dispose()

    _alembic(migrated, "downgrade", "0007")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        progress_table = conn.scalar(text("SELECT to_regclass('live_context_progress')"))
        attempt_table = conn.scalar(text("SELECT to_regclass('live_context_attempts')"))
    engine.dispose()
    _alembic(migrated, "upgrade", "head")
    assert progress_table is None
    assert attempt_table is None


_PAYLOAD_ONLY_NOTE = "0K9GVJT2C4Q90"
_OTHER_OLD_NOTE = "0K9GVJT2C4Q8Z"


def _insert_old_attempts(url: str) -> None:
    """0019 까지의 모양입니다. 열린 상태에는 payload 가 있고 재시도 횟수를 셉니다."""
    engine = create_engine(url)
    with engine.begin() as conn:
        for note_id in (_PAYLOAD_ONLY_NOTE, _OTHER_OLD_NOTE):
            conn.execute(
                text(
                    "INSERT INTO live_context_progress "
                    "(note_id, watermark_sequence, boundary_sequence) VALUES (:note_id, 0, NULL)"
                ),
                {"note_id": note_id},
            )
        # 옛 스키마는 note 당 열린 시도를 하나만 허용해서 열린 둘은 다른 note 에 둡니다.
        for run_key, note_id, status, retry_count, payload, failure in (
            ("0K9GVJT2C4Q91", _PAYLOAD_ONLY_NOTE, "PREPARED", 0, b"{}", None),
            ("0K9GVJT2C4Q92", _PAYLOAD_ONLY_NOTE, "PROCESSED", 0, b"{}", None),
            ("0K9GVJT2C4Q93", _OTHER_OLD_NOTE, "RETRYABLE_FAILURE", 2, None, "TimeoutError"),
            ("0K9GVJT2C4Q94", _OTHER_OLD_NOTE, "ABANDONED", 3, None, "REPUBLISH_EXHAUSTED"),
        ):
            conn.execute(
                text(
                    "INSERT INTO live_context_attempts "
                    "(run_key, note_id, from_sequence, to_sequence, status, retry_count, "
                    "payload, failure) VALUES (:run_key, :note_id, 1, 2, :status, "
                    ":retry_count, :payload, :failure)"
                ),
                {
                    "run_key": run_key,
                    "note_id": note_id,
                    "status": status,
                    "retry_count": retry_count,
                    "payload": payload,
                    "failure": failure,
                },
            )
    engine.dispose()


def _clear_live_ledger(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM live_context_attempts"))
        conn.execute(text("DELETE FROM live_context_progress"))
    engine.dispose()


def test_0020은_옛_시도_상태를_셋으로_접고_PROCESSED만_남긴다(migrated: str) -> None:
    """서버 run 이 정본이라 payload 를 다시 보낼 일이 없습니다. 열려 있던 옛 시도는
    되물을 payload 가 사라지므로 `MIGRATED` 사유로 닫습니다."""
    _alembic(migrated, "downgrade", "0019")
    try:
        _insert_old_attempts(migrated)
        _alembic(migrated, "upgrade", "head")
        engine = create_engine(migrated)
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT run_key, status, failure, delivery_count, finished_at IS NOT NULL "
                    "FROM live_context_attempts ORDER BY run_key"
                )
            ).all()
        engine.dispose()
    finally:
        _clear_live_ledger(migrated)

    assert [tuple(row) for row in rows] == [
        ("0K9GVJT2C4Q91", "STARTED", None, 1, False),
        ("0K9GVJT2C4Q92", "PROCESSED", None, 1, True),
        ("0K9GVJT2C4Q93", "FAILED", "TimeoutError", 1, True),
        ("0K9GVJT2C4Q94", "FAILED", "REPUBLISH_EXHAUSTED", 1, True),
    ]


def test_0020은_진행_중인_회의의_옛_실패만_다시_들게_한다(migrated: str) -> None:
    """끝난 회의는 회의 뒤 분석이 이미 돌아서 옛 lane 이 포기한 기록으로 둡니다(사용자 결정)."""
    _alembic(migrated, "downgrade", "0019")
    try:
        engine = create_engine(migrated)
        with engine.begin() as conn:
            for note_id, watermark, boundary in (
                ("0K9GVJT2C4QA1", 0, None),
                ("0K9GVJT2C4QA2", 2, 2),
            ):
                conn.execute(
                    text(
                        "INSERT INTO live_context_progress (note_id, watermark_sequence, "
                        "boundary_sequence) VALUES (:note_id, :watermark, :boundary)"
                    ),
                    {"note_id": note_id, "watermark": watermark, "boundary": boundary},
                )
            for run_key, note_id in (
                ("0K9GVJT2C4QA3", "0K9GVJT2C4QA1"),
                ("0K9GVJT2C4QA4", "0K9GVJT2C4QA2"),
            ):
                conn.execute(
                    text(
                        "INSERT INTO live_context_attempts (run_key, note_id, from_sequence, "
                        "to_sequence, status, retry_count, failure) VALUES (:run_key, :note_id, "
                        "1, 2, 'ABANDONED', 3, 'REPUBLISH_EXHAUSTED')"
                    ),
                    {"run_key": run_key, "note_id": note_id},
                )
        engine.dispose()
        _alembic(migrated, "upgrade", "head")
        engine = create_engine(migrated)
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT run_key, next_attempt_at IS NOT NULL FROM live_context_attempts "
                    "ORDER BY run_key"
                )
            ).all()
        engine.dispose()
    finally:
        _clear_live_ledger(migrated)

    assert [tuple(row) for row in rows] == [("0K9GVJT2C4QA3", True), ("0K9GVJT2C4QA4", False)]


def test_0020은_옛_피드가_다_못_받은_회의를_색인_대기열에_올린다(migrated: str) -> None:
    """피드 칸을 지우기 전에 옮기지 않으면 그 회의의 마지막 명제가 색인에 영영 안 들어갑니다."""
    _alembic(migrated, "downgrade", "0019")
    try:
        engine = create_engine(migrated)
        with engine.begin() as conn:
            for note_id, stopped in (("0K9GVJT2C4QB1", False), ("0K9GVJT2C4QB2", True)):
                conn.execute(
                    text(
                        "INSERT INTO live_context_progress (note_id, watermark_sequence, "
                        "boundary_sequence, feed_stopped) VALUES (:note_id, 2, 2, :stopped)"
                    ),
                    {"note_id": note_id, "stopped": stopped},
                )
        engine.dispose()
        _alembic(migrated, "upgrade", "head")
        engine = create_engine(migrated)
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT note_id, processed_at IS NOT NULL FROM live_context_progress "
                    "ORDER BY note_id"
                )
            ).all()
        engine.dispose()
    finally:
        _clear_live_ledger(migrated)

    assert [tuple(row) for row in rows] == [("0K9GVJT2C4QB1", True), ("0K9GVJT2C4QB2", False)]


def test_0020_downgrade는_처리된_시도가_있어도_끝난다(migrated: str) -> None:
    """옛 제약은 PROCESSED 에 payload 를 요구합니다. 0020 이 지운 칸이라 되돌릴 때 채워야 합니다."""
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO live_context_progress (note_id, watermark_sequence) "
                "VALUES ('0K9GVJT2C4Q9A', 3)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO live_context_attempts (run_key, note_id, from_sequence, to_sequence, "
                "status, delivery_count, started_at, finished_at) VALUES ('0K9GVJT2C4Q9B', "
                "'0K9GVJT2C4Q9A', 1, 3, 'PROCESSED', 1, now(), now())"
            )
        )
    engine.dispose()
    try:
        _alembic(migrated, "downgrade", "0019")
        _alembic(migrated, "upgrade", "head")
    finally:
        _clear_live_ledger(migrated)


def test_0009가_옛_chunk를_표준_단위로_이관한다(migrated: str) -> None:
    """검색 연속성은 지키고 segment 연결은 새 행부터입니다.

    옛 행에는 `chunk_index`·`start_ms` 밖에 없어 segment 로 되짚을 수 없습니다. 이관이
    빠지면 지난 회의가 채팅 검색에서 통째로 사라집니다.
    """
    _alembic(migrated, "downgrade", "0008")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_embeddings"
                " (note_id, chunk_index, text, start_ms, embedding)"
                " VALUES ('0HZX2K7M9Q4AF', 3, '옛 조각', 4200, :vector)"
            ),
            {"vector": "[" + ",".join(["0.1"] * 1536) + "]"},
        )
    engine.dispose()

    _alembic(migrated, "upgrade", "head")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT note_id, kind, from_sequence, text,"
                " metadata->>'chunk_index', start_ms"
                " FROM transcript_units"
            )
        ).one()
    engine.dispose()

    assert tuple(row) == ("0HZX2K7M9Q4AF", "CHUNK", None, "옛 조각", "3", 4200)


def test_이_배포는_옛_앱이_읽는_사본_칸과_배열을_안_지운다(migrated: str) -> None:
    """**파괴적 마이그레이션은 두 배포로 나눕니다** (`deploy/README.md`).

    새 앱은 후보 색인의 사본 칸(`revision`·`kind`·`status`…)과 단위 표의 `segment_ids` 를
    더는 안 씁니다. 그래도 이번 배포는 지우지 않고 기본값만 줍니다 — 새 앱의 INSERT 가
    NOT NULL 에 막히지 않고, 되돌린 옛 앱이 그 칸을 읽습니다. 지우는 것은 다음 배포의
    후속 마이그레이션 몫이고, 그때 이 검사도 같이 지웁니다.
    """
    engine = create_engine(migrated)
    with engine.begin() as conn:
        candidate_defaults = {
            row[0]: row[1]
            for row in conn.execute(
                text(
                    "SELECT column_name, column_default FROM information_schema.columns "
                    "WHERE table_name = 'candidate_index'"
                )
            ).fetchall()
        }
        conn.execute(
            text(
                "INSERT INTO candidate_index (note_id, candidate_id, created_sequence, content)"
                " VALUES ('0HZX2K7M9Q412', '0HZX2K7M9Q4C1', 1, '새 앱 모양의 행')"
            )
        )
        copied = conn.execute(
            text(
                "SELECT revision, kind, status FROM candidate_index"
                " WHERE candidate_id = '0HZX2K7M9Q4C1'"
            )
        ).one()
        unit_ids = conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
                " VALUES ('0HZX2K7M9Q412', 'BATCH', 1, 2, '배치 원문') RETURNING segment_ids"
            )
        ).scalar_one()
    engine.dispose()

    assert {"revision", "kind", "status", "evidence"} <= set(candidate_defaults)
    assert tuple(copied) == (1, "FACT", "OPEN")
    assert unit_ids == []


def test_0009는_같은_배치_구간을_두_번_안_쌓는다(migrated: str) -> None:
    """apply 재전송이 실제로 그 경로입니다. 부분 unique 색인이 두 벌을 막습니다."""
    engine = create_engine(migrated)
    insert = text(
        "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
        " VALUES ('0HZX2K7M9Q4AF', 'BATCH', 1, 4, '배치 원문')"
    )
    with engine.begin() as conn:
        conn.execute(insert)
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(insert)
    engine.dispose()


def test_0020이_피드_소비_상태와_그_색인을_지운다(migrated: str) -> None:
    """색인은 cycle 이 스냅숏에서 직접 씁니다. 남은 칸은 아무도 안 읽는 상태입니다."""
    indexes = _indexes(migrated, "live_context_progress")
    engine = create_engine(migrated)
    with engine.connect() as conn:
        columns = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'live_context_progress'"
                )
            )
        }
    engine.dispose()

    assert "ix_live_context_progress_feed" not in indexes
    assert not {"feed_cursor", "feed_stopped"} & columns


def test_0009가_소비자_없는_옛_회의를_정지로_채운다(migrated: str) -> None:
    """**기본값 false 로 두면 업그레이드가 과거 회의 전체를 피드 대상으로 만듭니다.**

    운영 DB 에는 끝난 회의가 쌓여 있어서, 그대로 켜면 전 회의 백필과 임베딩 재구매가
    한꺼번에 터집니다. 소비자(shortlist)가 없는 회의는 처음부터 정지 상태여야 합니다.
    """
    _alembic(migrated, "downgrade", "0008")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        for note_id, watermark, boundary, lane, failure in (
            ("0HZX2K7M9Q4A1", 3, None, "ACTIVE", None),
            ("0HZX2K7M9Q4A2", 2, 5, "ACTIVE", None),
            ("0HZX2K7M9Q4A3", 5, 5, "ACTIVE", None),
            ("0HZX2K7M9Q4A4", 1, None, "BLOCKED_AUTH", "LiveAuthError"),
        ):
            conn.execute(
                text(
                    "INSERT INTO live_context_progress"
                    " (note_id, watermark_sequence, boundary_sequence, lane_status, lane_failure)"
                    " VALUES (:n, :w, :b, :l, :f)"
                ),
                {"n": note_id, "w": watermark, "b": boundary, "l": lane, "f": failure},
            )
    engine.dispose()

    # 0020 이 이 칸을 지우므로 그 직전 판에서 읽습니다.
    _alembic(migrated, "upgrade", "0019")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        stopped = {
            str(row[0]): bool(row[1])
            for row in conn.execute(
                text("SELECT note_id, feed_stopped FROM live_context_progress ORDER BY note_id")
            ).fetchall()
        }
        conn.execute(text("DELETE FROM live_context_progress"))
        conn.commit()
    engine.dispose()
    _alembic(migrated, "upgrade", "head")

    assert stopped == {
        "0HZX2K7M9Q4A1": False,
        "0HZX2K7M9Q4A2": False,
        "0HZX2K7M9Q4A3": True,
        "0HZX2K7M9Q4A4": True,
    }


def test_0010이_세그먼트를_행으로_남기고_덩어리와_함께_지운다(migrated: str) -> None:
    """덩어리를 지우면 그 발화도 같이 갑니다. 남으면 어느 덩어리의 말인지 모릅니다."""
    engine = create_engine(migrated)
    with engine.begin() as conn:
        unit_id = conn.scalar(
            text(
                "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
                " VALUES ('0HZX2K7M9Q4B1', 'BATCH', 1, 2, '첫 발화 둘째 발화') RETURNING id"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_unit_segments"
                " (unit_id, ordinal, segment_id, sequence, text, start_ms)"
                " VALUES (:unit_id, 1, '0HZX2K7M9Q4B2', 1, '첫 발화', 0)"
            ),
            {"unit_id": unit_id},
        )
        conn.execute(text("DELETE FROM transcript_units WHERE id = :id"), {"id": unit_id})
        left = conn.scalar(text("SELECT count(*) FROM transcript_unit_segments"))
    engine.dispose()

    assert left == 0


def test_0010은_한_덩어리_안_같은_순서를_두_번_안_받는다(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.begin() as conn:
        unit_id = conn.scalar(
            text(
                "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
                " VALUES ('0HZX2K7M9Q4B3', 'BATCH', 3, 4, '배치 원문') RETURNING id"
            )
        )
    insert = text(
        "INSERT INTO transcript_unit_segments (unit_id, ordinal, segment_id, sequence, text)"
        " VALUES (:unit_id, 1, '0HZX2K7M9Q4B4', 3, '같은 자리')"
    )
    with engine.begin() as conn:
        conn.execute(insert, {"unit_id": unit_id})
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(insert, {"unit_id": unit_id})
    engine.dispose()


def test_0010이_metadata의_시각과_run_key를_컬럼으로_복사한다(migrated: str) -> None:
    """**키를 지우지 않습니다.** 읽는 쪽이 컬럼으로 옮겨가기 전까지 옛 행의 시각이
    0 으로 나오면 안 됩니다."""
    _alembic(migrated, "downgrade", "0009")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text, metadata)"
                " VALUES ('0HZX2K7M9Q4B5', 'CHUNK', '옛 조각',"
                ' \'{"chunk_index": 3, "start_ms": 4200, "run_key": "r1"}\')'
            )
        )
    engine.dispose()

    _alembic(migrated, "upgrade", "head")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT run_key, start_ms, metadata FROM transcript_units"
                " WHERE note_id = '0HZX2K7M9Q4B5'"
            )
        ).one()
    engine.dispose()

    assert tuple(row) == (
        "r1",
        4200,
        {"chunk_index": 3, "start_ms": 4200, "run_key": "r1"},
    )


def test_0010이_포기_표식을_임베딩_상태로_올린다(migrated: str) -> None:
    _alembic(migrated, "downgrade", "0009")
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text, metadata)"
                " VALUES ('0HZX2K7M9Q4B6', 'CHUNK', '포기한 조각',"
                ' \'{"embedding_abandoned": "provider_rejected"}\')'
            )
        )
    engine.dispose()

    _alembic(migrated, "upgrade", "head")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        status = conn.scalar(
            text("SELECT embedding_status FROM transcript_units WHERE note_id = '0HZX2K7M9Q4B6'")
        )
    engine.dispose()

    assert status == "ABANDONED"


def test_0010_downgrade가_승격한_값과_포기_표식을_metadata로_되돌린다(migrated: str) -> None:
    """이 버전의 `record_batch()` 가 만든 행은 `metadata` 가 비어 있고 값은 컬럼에만 있습니다.

    되돌릴 때 컬럼을 그냥 지우면 옛 앱이 보는 시각이 `00:00` 이 되고 run_key 가 사라집니다.
    """
    engine = create_engine(migrated)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units"
                " (note_id, kind, text, start_ms, run_key, embedding_status, metadata)"
                " VALUES ('0HZX2K7M9Q4B7', 'BATCH', '본문', 8100, '0HZX2K7M9Q4R1', 'ABANDONED', '{}')"
            )
        )
    engine.dispose()

    _alembic(migrated, "downgrade", "0009")

    engine = create_engine(migrated)
    with engine.connect() as conn:
        metadata = conn.scalar(
            text("SELECT metadata FROM transcript_units WHERE note_id = '0HZX2K7M9Q4B7'")
        )
    engine.dispose()
    _alembic(migrated, "upgrade", "head")

    assert metadata == {
        "start_ms": 8100,
        "run_key": "0HZX2K7M9Q4R1",
        "embedding_abandoned": "provider_rejected",
    }


def test_0028은_진행_중인_회의만_관계_판정_대기로_표시한다(migrated: str) -> None:
    """배포 때 끝난 회의를 소급 판정하지 않습니다(APP-922 사용자 결정)."""
    _alembic(migrated, "downgrade", "0027")
    try:
        engine = create_engine(migrated)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO live_context_progress (note_id, watermark_sequence, "
                    "boundary_sequence) VALUES ('0K9GVJT2C4Q81', 3, NULL), ('0K9GVJT2C4Q82', 3, 3)"
                )
            )
        _alembic(migrated, "upgrade", "head")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT note_id, relation_mark > relation_drained_mark "
                    "FROM live_context_progress ORDER BY note_id"
                )
            ).all()
        engine.dispose()
    finally:
        _clear_live_ledger(migrated)

    assert [tuple(row) for row in rows] == [("0K9GVJT2C4Q81", True), ("0K9GVJT2C4Q82", False)]


def test_0028을_되돌리면_멈춘_lane_을_다시_ACTIVE_로_돌린다(migrated: str) -> None:
    """되돌린 앱은 `STOPPED_IDLE` 을 모르고 옛 lane 제약도 그 값을 받지 않습니다."""
    engine = create_engine(migrated)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO live_context_progress (note_id, watermark_sequence, lane_status, "
                    "lane_failure) VALUES ('0K9GVJT2C4Q83', 3, 'STOPPED_IDLE', '멈춤')"
                )
            )
        _alembic(migrated, "downgrade", "0027")
        with engine.connect() as conn:
            status = conn.execute(
                text(
                    "SELECT lane_status FROM live_context_progress WHERE note_id = '0K9GVJT2C4Q83'"
                )
            ).scalar_one()
    finally:
        _alembic(migrated, "upgrade", "head")
        _clear_live_ledger(migrated)
        engine.dispose()

    assert status == "ACTIVE"


def test_0029를_되돌리면_안건_표_둘이_사라지고_다시_올리면_돌아온다(migrated: str) -> None:
    _alembic(migrated, "downgrade", "0028")
    gone = _tables(migrated, ("agenda_index", "agenda_settle_progress"))
    _alembic(migrated, "upgrade", "head")

    assert (gone, _tables(migrated, ("agenda_index", "agenda_settle_progress"))) == (
        set(),
        {"agenda_index", "agenda_settle_progress"},
    )


def _tables(url: str, names: tuple[str, ...]) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as conn:
        found = {
            row[0]
            for row in conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_name = ANY(:n)"),
                {"n": list(names)},
            )
        }
    engine.dispose()
    return found
