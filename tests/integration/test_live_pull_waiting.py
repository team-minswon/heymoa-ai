"""대기 칸을 지금 다시 들게 당기는 저장소 메서드입니다. 운영자 명령과 회의 종료가 같이 부릅니다.

당긴 구간은 폴링의 대기 칸 읽기에 그대로 듭니다.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from heymoa.application.dto.live.dispatch import Attempt
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from tests.factories.policies import BUDGET, POOL

NOTE = parse_tsid("01JAAAAAAAAAA")
RUN_1 = parse_tsid("01JCCCCCCCCCC")
RUN_2 = parse_tsid("01JDDDDDDDDDD")
NOW = datetime(2026, 9, 28, 9, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=30)


@pytest.fixture
async def store(migrated: str) -> AsyncIterator[PgLiveProgressRepository]:
    """대기 칸 둘(1–3, 4–6)이 30분 뒤에 다시 들 회의입니다."""
    engine = create_engine(migrated, POOL, BUDGET)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    repository = PgLiveProgressRepository(create_session_factory(engine), clock=lambda: NOW)
    for run_key, start in ((RUN_1, 1), (RUN_2, 4)):
        attempt = Attempt(run_key, NOTE, start, start + 2, delivery_count=3)
        await repository.save_started(attempt)
        await repository.record_failed(
            attempt.as_failed("TimeoutError", next_attempt_at=LATER), advance_watermark=True
        )
    yield repository
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE live_context_attempts, live_context_progress"))
    await engine.dispose()


async def test_당긴_회의의_대기_칸은_폴링이_지금_읽는다(store: PgLiveProgressRepository) -> None:
    await store.pull_waiting(NOTE, NOW)

    assert [a.run_key for a in await store.find_waiting(NOTE, NOW)] == [RUN_1, RUN_2]


async def test_구간을_주면_겹치는_대기_칸만_당긴다(store: PgLiveProgressRepository) -> None:
    assert [a.run_key for a in await store.pull_waiting(NOTE, NOW, (5, 9))] == [RUN_2]


async def test_뒤의_처리로_닫힌_대기_칸은_당기지_않는다(store: PgLiveProgressRepository) -> None:
    """닫힌 구간을 되살리면 이미 처리된 줄을 한 번 더 읽습니다."""
    await store.record_relay(NOW, (RUN_1,), {})

    assert [a.run_key for a in await store.pull_waiting(NOTE, NOW)] == [RUN_2]
