"""키워드 레인 — 실제 Postgres + pg_trgm.

**문턱을 어떻게 거느냐가 본론입니다.** `%` 연산자는 세션 설정을 읽습니다. 안 걸면 기본
0.3이라 짧은 용어가 통째로 안 잡히고, `WHERE similarity(...) >= 문턱`으로 우회하면
전수 계산이라 질의당 몇 초가 됩니다. 둘 다 조용히 틀어지는 쪽이라 여기서 봅니다.
"""

from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.persistence.search import TranscriptTrigramDao, transcript_trigram_dao
from tests.doubles.database import database_for

NOTE_ID = "0NOTE00000001"
OTHER_NOTE = "0NOTE00000002"
SCOPE = NoteScopeVo("0WS00000001", (NOTE_ID,))

THRESHOLD = 0.03

_ROWS = (
    (NOTE_ID, 0, "배포 파이프라인 롤백 절차를 다시 정합니다", 0),
    (NOTE_ID, 1, "회의실 예약은 다음 주에 옮깁니다", 1000),
    (OTHER_NOTE, 0, "배포 파이프라인 롤백 절차를 다시 정합니다", 0),
)


@pytest.fixture
def seeded(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        for note_id, chunk_index, body, start_ms in _ROWS:
            conn.execute(
                text(
                    "INSERT INTO transcript_units"
                    " (note_id, kind, text, embedding, metadata)"
                    " VALUES (:n, 'CHUNK', :t, :e,"
                    "         jsonb_build_object('chunk_index', :c, 'start_ms', :s))"
                ),
                {"n": note_id, "c": chunk_index, "t": body, "s": start_ms, "e": str([0.0] * 1536)},
            )
    engine.dispose()
    yield schema


@pytest.fixture
async def lane(seeded: str) -> AsyncIterator[TranscriptTrigramDao]:
    database = database_for(seeded)
    yield TranscriptTrigramDao(database, THRESHOLD)
    database.engine.dispose()


async def test_기본_문턱이면_못_찾을_짧은_질의를_찾는다(lane: TranscriptTrigramDao) -> None:
    """`set_config`가 빠지면 기본 0.3이라 여기서 0건이 됩니다."""
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert [hit.hit.start_ms for hit in found] == [0]


async def test_범위_밖_노트는_같은_본문이어도_안_나온다(lane: TranscriptTrigramDao) -> None:
    """같은 말이 남의 노트에도 있습니다. 필터가 빠지면 워크스페이스가 새어 나갑니다."""
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert {hit.hit.note_id for hit in found} == {NOTE_ID}


async def test_겹치지_않는_질의는_아무것도_안_올린다(lane: TranscriptTrigramDao) -> None:
    found = await lane.find_similar(SCOPE, "환율 헤지 포지션", 5)

    assert found == []


async def test_올린_조각에_키워드_축을_달아_준다(lane: TranscriptTrigramDao) -> None:
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert found[0].channels == {RetrievalChannel.TRIGRAM}


async def test_문턱을_올린_레인은_같은_풀에서도_따로_판정한다(seeded: str) -> None:
    """느슨한 레인이 먼저 돌아도 엄한 레인이 그 문턱을 물려받으면 안 됩니다."""
    database = database_for(seeded)
    loose = TranscriptTrigramDao(database, THRESHOLD)
    strict = TranscriptTrigramDao(database, 0.9)

    await loose.find_similar(SCOPE, "롤백", 5)
    found = await strict.find_similar(SCOPE, "롤백", 5)
    database.engine.dispose()

    assert found == []


def test_trigram_색인이_실제로_있다(seeded: str) -> None:
    """색인이 없으면 테스트는 다 통과하는데 운영에서 전수 계산이 됩니다."""
    engine = create_engine(seeded)
    with engine.connect() as conn:
        indexed = conn.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_transcript_units_trgm'")
        )
    engine.dispose()

    assert indexed is not None and "gin_trgm_ops" in indexed


async def test_ORM_이_만든_질의도_trigram_연산자를_맨_칸에_겁니다(
    seeded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """질의를 ORM 식으로 옮기면서 연산자가 색인을 못 타는 모양(캐스트 · 함수 감싸기)이 되면
    결과는 같고 운영에서만 전수 계산이 됩니다. 실제로 나간 SQL 을 그대로 EXPLAIN 합니다.

    어느 색인을 고를지는 행 수에 달려 작은 시험 표에서는 회의 색인을 고릅니다. 운영 규모의
    계획은 기준선(`docs/issues/APP-862-db-access-layer/docs/baseline.md`)이 잽니다. `%` 는 범위가 커서 표 전체
    색인으로 가는 갈래만 씁니다."""
    monkeypatch.setattr(transcript_trigram_dao, "_SCOPE_FIRST_MAX_ROWS", 0)
    database = database_for(seeded)
    sent: list[tuple[str, Any]] = []

    def capture(*args: Any) -> None:
        if "similarity(" in args[2]:
            sent.append((args[2], args[3]))

    event.listen(database.engine, "before_cursor_execute", capture)
    try:
        await TranscriptTrigramDao(database, THRESHOLD).find_similar(SCOPE, "롤백", 5)
    finally:
        event.remove(database.engine, "before_cursor_execute", capture)
    [(statement, parameters)] = sent
    with database.engine.begin() as conn:
        plan = "\n".join(row[0] for row in conn.exec_driver_sql(f"EXPLAIN {statement}", parameters))
    database.engine.dispose()

    assert "(text % '롤백'::text)" in plan


async def test_범위가_커서_표_전체_색인으로_가도_결과가_같습니다(
    seeded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """범위 크기로 쿼리 모양만 고릅니다. 어느 쪽이든 같은 조각을 같은 순서로 돌려줘야 합니다."""
    database = database_for(seeded)
    lane = TranscriptTrigramDao(database, THRESHOLD)
    scope_first = await lane.find_similar(SCOPE, "롤백", 5)
    monkeypatch.setattr(transcript_trigram_dao, "_SCOPE_FIRST_MAX_ROWS", 0)

    whole_table = await lane.find_similar(SCOPE, "롤백", 5)
    database.engine.dispose()

    assert whole_table == scope_first


async def test_범위_행이_상한과_같으면_범위_먼저_갈래를_탑니다(
    seeded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """범위 회의의 행은 둘입니다. 상한을 둘로 두면 경계값에서 표 전체 색인으로 새지 않아야 합니다."""
    monkeypatch.setattr(transcript_trigram_dao, "_SCOPE_FIRST_MAX_ROWS", 2)
    database = database_for(seeded)
    sent: list[str] = []

    def capture(*args: Any) -> None:
        if "similarity(" in args[2]:
            sent.append(args[2])

    event.listen(database.engine, "before_cursor_execute", capture)
    try:
        await TranscriptTrigramDao(database, THRESHOLD).find_similar(SCOPE, "롤백", 5)
    finally:
        event.remove(database.engine, "before_cursor_execute", capture)
    database.engine.dispose()

    assert "MATERIALIZED" in sent[0]
