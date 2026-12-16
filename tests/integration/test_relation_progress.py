"""회의 중 관계 thread 의 진행 저장(APP-924)."""

from collections.abc import Iterator, Sequence

import pytest
from sqlalchemy import text

from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao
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


async def _open_attempt(database: TransactionRunner, note: Tsid) -> AttemptDto:
    attempt = AttemptDto(new_tsid(), note, 1, 1)
    assert await LiveProgressDao(database).save_started_attempt(attempt)
    return attempt


async def _save(
    database: TransactionRunner, note: Tsid, changes: Sequence[EndpointChangeDto]
) -> None:
    """시도 하나가 끝점 변화를 쌓고 정상으로 닫힙니다."""
    attempt = await _open_attempt(database, note)
    await RelationProgressDao(database).save_endpoint_changes(attempt, changes)
    await LiveProgressDao(database).update_attempt_processed(attempt.as_processed())


async def test_소비된_끝점_변화를_같은_시도의_회수가_다시_쌓지_않는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    """변화를 쌓고 시도를 닫기 전에 죽으면, 관계 thread 가 소비한 뒤에 회수가 같은 변화를 들고 옵니다."""
    note = new_tsid()
    change = EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)
    attempt = await _open_attempt(database, note)
    await LiveProgressDao(database).save_pending_endpoints(attempt, [change])
    await progress.save_endpoint_changes(attempt, [change])
    await progress.record_relation_advance(note, new_tsid(), 4, [], 1)

    await progress.save_endpoint_changes(attempt, [change])

    assert await progress.find_endpoint_changes(note) == ()


async def test_쌓기_전에_죽은_시도의_변화는_회수가_쌓는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    change = EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)
    attempt = await _open_attempt(database, note)
    await LiveProgressDao(database).save_pending_endpoints(attempt, [change])

    await progress.save_endpoint_changes(attempt, [change])

    assert await progress.find_endpoint_changes(note) == (change,)


async def test_닫힌_시도는_끝점_변화를_쌓지_않는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    change = EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)
    attempt = await _open_attempt(database, note)
    await LiveProgressDao(database).update_attempt_processed(attempt.as_processed())

    await progress.save_endpoint_changes(attempt, [change])

    assert await progress.find_endpoint_changes(note) == ()


async def test_같은_끝점_변화를_다시_적어도_한_번만_남는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    change = EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)
    await _save(database, note, [change])

    await _save(database, note, [change])

    assert await progress.find_endpoint_changes(note) == (change,)


async def test_끝점_변화는_쌓인_순서로_읽힌다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    await _save(
        database, note, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )
    await _save(
        database, note, [EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1)]
    )
    assert await progress.find_endpoint_changes(note) == (
        EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1),
        EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1),
    )


def _live_progress(database: TransactionRunner, note_id: Tsid) -> None:
    """실시간 lane 이 이 회의를 따라가기 시작했습니다. 관계 thread 가 본 명제는 이 행에 남습니다."""
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO live_context_progress (note_id, watermark_sequence, lane_status) "
                "VALUES (:note, 0, 'ACTIVE')"
            ),
            {"note": str(note_id)},
        )


async def test_전진은_반응한_만큼만_앞에서_지우고_그사이_쌓인_것은_남긴다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    _live_progress(database, note)
    await _save(
        database, note, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )
    await _save(
        database, note, [EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1)]
    )
    await progress.record_relation_advance(note, new_tsid(), 4, [], 1)
    assert await progress.find_endpoint_changes(note) == (
        EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1),
    )


async def test_가진_것보다_많이_지우면_비운다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    _live_progress(database, note)
    await _save(
        database, note, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )
    await progress.record_relation_advance(note, new_tsid(), 4, [], 5)
    assert await progress.find_endpoint_changes(note) == ()


async def test_본_명제는_구간마다_덧붙여_남는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    """앞 구간에 본 명제를 덮으면 다음 구간이 그것을 새 명제로 다시 묻습니다."""
    note = new_tsid()
    _live_progress(database, note)
    await _save(database, note, [])
    await progress.record_relation_advance(note, new_tsid(), 4, ["A"], 0)
    await progress.record_relation_advance(note, new_tsid(), 8, ["B"], 0)
    assert await progress.find_linked_proposals(note) == {"A", "B"}


async def test_같은_전진을_다시_돌면_그사이_쌓인_끝점_변화를_지우지_않는다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    """커서 기록 뒤 checkpoint 를 못 남겨 전진이 다시 돌아도, 새로 쌓인 반응 대상을 잃지 않습니다."""
    note = new_tsid()
    _live_progress(database, note)
    await _save(
        database, note, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )
    key = new_tsid()
    await progress.record_relation_advance(note, key, 4, ["A"], 1)
    await _save(
        database, note, [EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1)]
    )
    await progress.record_relation_advance(note, key, 4, ["A"], 1)
    assert await progress.find_endpoint_changes(note) == (
        EndpointChangeDto("B", EndpointChange.RESOLVE, ProposalKind.DECISION, 1),
    )


async def test_끝점_변화가_쌓인_적_없는_회의는_빈_목록이다(progress: RelationProgressDao) -> None:
    assert await progress.find_endpoint_changes(new_tsid()) == ()


async def test_준비된_명제는_임베딩이_끝났거나_포기한_것뿐이다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    note = new_tsid()
    with database.engine.begin() as connection:
        for candidate, status in (("A", "EMBEDDED"), ("B", "PENDING"), ("C", "ABANDONED")):
            connection.execute(
                text(
                    "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                    "embedding_status, revision, kind, status) "
                    "VALUES (:id, :note, 1, '본문', :status, 1, 'DECISION', 'OPEN')"
                ),
                {"id": f"{candidate}{str(note)[1:]}", "note": str(note), "status": status},
            )
    ready = await progress.find_ready_proposals(note)
    assert {r[0] for r in ready} == {"A", "C"}


async def test_커서가_그대로인_마무리도_반응한_끝점_변화를_지운다(
    database: TransactionRunner, progress: RelationProgressDao
) -> None:
    """끝난 회의에서 커서가 이미 끝인데 변화만 남아 돈 마무리입니다. 안 지우면 같은 반응을 다시 씁니다."""
    note = new_tsid()
    _live_progress(database, note)
    await _save(database, note, [])
    await progress.record_relation_advance(note, new_tsid(), 4, [], 0)
    await _save(
        database, note, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )
    await progress.record_relation_advance(note, new_tsid(), 4, [], 1)
    assert await progress.find_endpoint_changes(note) == ()
