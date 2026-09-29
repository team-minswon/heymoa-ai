"""피드 소비자는 회의마다 하나 — 실제 Postgres advisory lock.

**ECS 에 ai 가 둘입니다.** 잠금이 없으면 두 태스크가 같은 회의를 0.1초 차로 둘 다 받아
임베딩을 두 번 삽니다. 태스크마다 엔진이 따로라 여기서도 엔진을 둘 띄웁니다.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.proposal_changes import FeedRevision, ProposalChangePage
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.feed import (
    FeedPosition,
    LiveFeedProgress,
    ProposalChangeFeed,
)
from heymoa.application.interfaces.proposal_index import EmbeddingFill, ProposalIndex
from heymoa.application.services.proposal_changes import ProposalChangeService
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import Deleted
from tests.factories.policies import POOL

NOTE = parse_tsid("0K9GVJT2C4Q2A")


class _HeldFeed(ProposalChangeFeed):
    """첫 호출을 붙잡아 둡니다. 한 인스턴스가 받는 도중에 다른 인스턴스가 도는 판입니다."""

    def __init__(self) -> None:
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def changes(self, note_id: Tsid, *, since: str | None, limit: int) -> ProposalChangePage:
        self.calls += 1
        if self.calls == 1:
            self.entered.set()
            await self.release.wait()
        return ProposalChangePage(())


class _Progress(LiveFeedProgress):
    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        return (FeedPosition(NOTE, "9"),)

    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        return True

    async def stop_feed(self, note_id: Tsid) -> None:
        return None

    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        return None


class _Index(ProposalIndex):
    async def upsert_proposals(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        return None

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        return EmbeddingFill(0, pending=False)


@pytest.fixture
async def engines(schema: str) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    first, second = create_engine(schema, POOL), create_engine(schema, POOL)
    yield first, second
    await first.dispose()
    await second.dispose()


def _instance(engine: AsyncEngine, feed: ProposalChangeFeed) -> ProposalChangeService:
    return ProposalChangeService(
        feed,
        _Progress(),
        _Index(),
        running=PgSingleFlight(engine),
        feed_policy=load_policies().candidate_feed,
        deleted_notes=Deleted(),
    )


async def test_한_인스턴스가_받는_동안_다른_인스턴스는_그_회의를_안_받습니다(
    engines: tuple[AsyncEngine, AsyncEngine],
) -> None:
    feed = _HeldFeed()
    first = asyncio.create_task(_instance(engines[0], feed).tick())
    await feed.entered.wait()

    report = await _instance(engines[1], feed).tick()
    feed.release.set()
    await first

    assert (feed.calls, report.notes[0].lock_missed) == (1, True)


async def test_받던_인스턴스가_끝나면_다른_인스턴스가_이어_받습니다(
    engines: tuple[AsyncEngine, AsyncEngine],
) -> None:
    """**잠금은 주기 하나만 쥡니다.** 놓고 나면 누가 받아도 됩니다 — 배포로 한쪽이 내려가도 그렇습니다."""
    feed = _HeldFeed()
    feed.release.set()
    await _instance(engines[0], feed).tick()

    report = await _instance(engines[1], feed).tick()

    assert (feed.calls, report.notes[0].lock_missed) == (2, False)


async def test_받던_인스턴스가_배포로_취소되면_잠금이_풀려_다른_인스턴스가_받습니다(
    engines: tuple[AsyncEngine, AsyncEngine],
) -> None:
    """**종료 신호가 주기를 끊어도 잠금이 남지 않습니다.** 남으면 그 회의는 새 태스크가 못 받습니다."""
    feed = _HeldFeed()
    first = asyncio.create_task(_instance(engines[0], feed).tick())
    await feed.entered.wait()
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    feed.release.set()

    report = await _instance(engines[1], feed).tick()

    assert report.notes[0].lock_missed is False


async def test_dispatch_가_그_회의를_잡고_있어도_피드는_돕니다(
    engines: tuple[AsyncEngine, AsyncEngine],
) -> None:
    """dispatch 는 note id 그대로를 키로 씁니다. 같은 키면 cycle 내내 피드가 굶습니다."""
    feed = _HeldFeed()
    feed.release.set()

    async with PgSingleFlight(engines[0]).claim(str(NOTE)) as dispatch_claimed:
        report = await _instance(engines[1], feed).tick()

    assert (dispatch_claimed, report.notes[0].lock_missed) == (True, False)
