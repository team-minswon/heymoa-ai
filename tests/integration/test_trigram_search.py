"""키워드 레인 — 실제 Postgres + pg_trgm.

**문턱을 어떻게 거느냐가 본론입니다.** `%` 연산자는 세션 설정을 읽습니다. 안 걸면 기본
0.3이라 짧은 용어가 통째로 안 잡히고, `WHERE similarity(...) >= 문턱`으로 우회하면
전수 계산이라 질의당 몇 초가 됩니다. 둘 다 조용히 틀어지는 쪽이라 여기서 봅니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgTrigramSearch
from tests.factories.policies import BUDGET, POOL

NOTE_ID = "0NOTE00000001"
OTHER_NOTE = "0NOTE00000002"
SCOPE = NoteScope("0WS00000001", (NOTE_ID,))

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
async def lane(seeded: str) -> AsyncIterator[PgTrigramSearch]:
    engine = create_async_engine(seeded, POOL, BUDGET)
    yield PgTrigramSearch(create_session_factory(engine), THRESHOLD)
    await engine.dispose()


async def test_기본_문턱이면_못_찾을_짧은_질의를_찾는다(lane: PgTrigramSearch) -> None:
    """`set_config`가 빠지면 기본 0.3이라 여기서 0건이 됩니다."""
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert [hit.hit.start_ms for hit in found] == [0]


async def test_범위_밖_노트는_같은_본문이어도_안_나온다(lane: PgTrigramSearch) -> None:
    """같은 말이 남의 노트에도 있습니다. 필터가 빠지면 워크스페이스가 새어 나갑니다."""
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert {hit.hit.note_id for hit in found} == {NOTE_ID}


async def test_겹치지_않는_질의는_아무것도_안_올린다(lane: PgTrigramSearch) -> None:
    found = await lane.find_similar(SCOPE, "환율 헤지 포지션", 5)

    assert found == []


async def test_올린_조각에_키워드_축을_달아_준다(lane: PgTrigramSearch) -> None:
    found = await lane.find_similar(SCOPE, "롤백", 5)

    assert found[0].channels == {RetrievalChannel.TRIGRAM}


async def test_문턱을_올린_레인은_같은_풀에서도_따로_판정한다(seeded: str) -> None:
    """느슨한 레인이 먼저 돌아도 엄한 레인이 그 문턱을 물려받으면 안 됩니다."""
    engine = create_async_engine(seeded, POOL, BUDGET)
    factory = create_session_factory(engine)
    loose = PgTrigramSearch(factory, THRESHOLD)
    strict = PgTrigramSearch(factory, 0.9)

    await loose.find_similar(SCOPE, "롤백", 5)
    found = await strict.find_similar(SCOPE, "롤백", 5)
    await engine.dispose()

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
