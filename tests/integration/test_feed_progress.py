"""피드 소비 상태 — 실제 Postgres.

**어느 회의를 매 주기 훑는가가 본론입니다.** dispatch 의 진행 조건을 그대로 쓰면 마지막
apply 가 만든 operation 을 영영 못 받고, 아무 조건도 안 걸면 영구 원장 전체를 훑습니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live.feed import PgLiveFeedProgress
from tests.factories.policies import POOL

NOTE = parse_tsid("0K9GVJT2C4Q2A")


def _seed(url: str, *, watermark: int, boundary: int | None) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO live_context_progress"
                " (note_id, watermark_sequence, boundary_sequence, lane_status)"
                " VALUES (:n, :w, :b, 'ACTIVE')"
            ),
            {"n": str(NOTE), "w": watermark, "b": boundary},
        )
    engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE live_context_attempts, live_context_progress CASCADE"))
    engine.dispose()
    yield schema


@pytest.fixture
async def progress(empty: str) -> AsyncIterator[PgLiveFeedProgress]:
    engine = create_async_engine(empty, POOL)
    yield PgLiveFeedProgress(create_session_factory(engine))
    await engine.dispose()


async def test_처리를_마친_회의도_피드_대상에_남습니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    """**마지막 apply 가 만든 operation 이 아직 남아 있습니다.**

    dispatch 의 `watermark < boundary` 를 쓰면 여기서 회의가 빠져 그 operation 을 영영
    못 받습니다.
    """
    _seed(empty, watermark=5, boundary=5)

    assert [item.note_id for item in await progress.load_active_positions()] == [NOTE]


async def test_처리를_마쳤음을_position에_싣습니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    """서비스가 언제 동결해도 되는지를 이 값으로 압니다."""
    _seed(empty, watermark=5, boundary=5)

    assert (await progress.load_active_positions())[0].processed_to_end is True


async def test_아직_도는_회의는_처리_완료로_안_싣습니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    _seed(empty, watermark=2, boundary=5)

    assert (await progress.load_active_positions())[0].processed_to_end is False


async def test_멈춘_회의는_다음_주기부터_안_옵니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    _seed(empty, watermark=5, boundary=5)

    await progress.stop_feed(NOTE)

    assert await progress.load_active_positions() == ()


async def test_lane이_막히면_피드도_안_돕니다(progress: PgLiveFeedProgress, empty: str) -> None:
    _seed(empty, watermark=2, boundary=None)

    await progress.block_lane(NOTE, LaneStatus.BLOCKED_AUTH, "LiveAuthError")

    assert await progress.load_active_positions() == ()


async def test_lane_전이를_dispatch와_같은_원장에_씁니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    _seed(empty, watermark=2, boundary=None)

    await progress.block_lane(NOTE, LaneStatus.STOPPED_NOT_FOUND, "LiveSnapshotStoppedError")

    engine = create_engine(empty)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT lane_status, lane_failure FROM live_context_progress")
        ).one()
    engine.dispose()

    assert tuple(row) == ("STOPPED_NOT_FOUND", "LiveSnapshotStoppedError")


async def test_커서를_남기면_다음_주기가_이어_받습니다(
    progress: PgLiveFeedProgress, empty: str
) -> None:
    _seed(empty, watermark=2, boundary=None)

    await progress.save_cursor(NOTE, "1024")

    assert (await progress.load_active_positions())[0].cursor == "1024"
