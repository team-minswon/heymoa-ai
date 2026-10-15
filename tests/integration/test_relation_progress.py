"""회의 중 관계 thread 의 진행 저장(APP-924)."""

from collections.abc import Iterator

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.relation_progress_dao import RelationProgressDao
from tests.doubles.database import database_for

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def database(migrated: str) -> Iterator[TransactionRunner]:
    made = database_for(migrated)
    yield made
    made.engine.dispose()


@pytest.fixture
def progress(database: TransactionRunner) -> RelationProgressDao:
    return RelationProgressDao(database)


async def test_끝점_변화는_쌓인_순서로_읽힌다(progress: RelationProgressDao) -> None:
    note = new_tsid()
    await progress.save_endpoint_changes(note, [("A", EndpointChange.AMEND)])
    await progress.save_endpoint_changes(note, [("B", EndpointChange.RESOLVE)])
    assert await progress.find_endpoint_changes(note) == (
        ("A", EndpointChange.AMEND),
        ("B", EndpointChange.RESOLVE),
    )


async def test_앞에서부터_지우면_그사이_쌓인_것은_남는다(progress: RelationProgressDao) -> None:
    note = new_tsid()
    await progress.save_endpoint_changes(note, [("A", EndpointChange.AMEND)])
    await progress.save_endpoint_changes(note, [("B", EndpointChange.RESOLVE)])
    await progress.drop_endpoint_changes(note, 1)
    assert await progress.find_endpoint_changes(note) == (("B", EndpointChange.RESOLVE),)


async def test_가진_것보다_많이_지우면_비운다(progress: RelationProgressDao) -> None:
    note = new_tsid()
    await progress.save_endpoint_changes(note, [("A", EndpointChange.AMEND)])
    await progress.drop_endpoint_changes(note, 5)
    assert await progress.find_endpoint_changes(note) == ()
