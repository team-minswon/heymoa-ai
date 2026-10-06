"""실시간 시도 로그와 진행 상태의 DB 불변식입니다."""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import cast

import anyio
import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import IntegrityError

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.dispatch import AttemptDto, LiveProgressDto
from heymoa.application.dto.relations import RelationCountsDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import RelationFlow, UnjudgedNoteDto
from heymoa.application.services.relations.live_relation_service import LiveRelationService
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.live_index_dao import LiveIndexDao
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao
from heymoa.infrastructure.persistence.live.records import LiveProgressRecord
from heymoa.infrastructure.persistence.live.relation_claim_dao import RelationClaimDao
from heymoa.infrastructure.persistence.live.relation_queue_dao import RelationQueueDao
from heymoa.infrastructure.persistence.live.statements import ensure_progress_statement
from tests.doubles.database import database_for

RepositoryFixture = tuple[LiveProgressDao, Engine]

NOTE = parse_tsid("01JAAAAAAAAAA")
OTHER_NOTE = parse_tsid("01JBBBBBBBBBB")
RUN_1 = parse_tsid("01JCCCCCCCCCC")
RUN_2 = parse_tsid("01JDDDDDDDDDD")
NOW = datetime(2026, 9, 28, 9, 0, tzinfo=UTC)


_TRUNCATE = text("TRUNCATE live_context_attempts, live_context_progress")


@pytest.fixture
def database(migrated: str) -> Iterator[TransactionRunner]:
    made = database_for(migrated)
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
    yield made
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
    made.engine.dispose()


@pytest.fixture
def repository(database: TransactionRunner) -> RepositoryFixture:
    return LiveProgressDao(database, clock=lambda: NOW), database.engine


@pytest.fixture
def indexing(database: TransactionRunner) -> LiveIndexDao:
    return LiveIndexDao(database)


@pytest.fixture
def arrivals(database: TransactionRunner) -> Iterator[RelationQueueDao]:
    yield RelationQueueDao(database)
    with database.engine.begin() as connection:
        connection.execute(text("DELETE FROM candidate_index"))


def _seed_progress(engine: Engine) -> None:
    """관계 흐름에 드는 회의는 분류 lane 이 진행 행을 먼저 세웁니다."""
    with engine.begin() as connection:
        connection.execute(ensure_progress_statement(NOTE))


def _attempt(
    *,
    note_id: Tsid = NOTE,
    run_key: Tsid = RUN_1,
    from_sequence: int = 1,
    to_sequence: int = 3,
    delivery_count: int = 1,
) -> AttemptDto:
    return AttemptDto(run_key, note_id, from_sequence, to_sequence, delivery_count=delivery_count)


async def test_boundary_0을_저장하고_같은_값만_멱등적으로_허용한다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    first = await store.update_boundary(NOTE, 0)
    second = await store.update_boundary(NOTE, 0)

    assert first == LiveProgressDto(NOTE, watermark_sequence=0, boundary_sequence=0)
    assert second == first
    with pytest.raises(ValueError):
        await store.update_boundary(NOTE, 1)


async def test_시도를_세우면_진행_행이_같이_생기고_열린_시도로_읽힌다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository

    await store.save_started_attempt(_attempt())
    state = await store.find_state_by_note_id(NOTE)

    assert state.progress == LiveProgressDto(NOTE, 0, None)
    assert state.attempt == _attempt()
    assert await store.find_pending_note_ids() == (NOTE,)


async def test_처리로_닫으면_watermark가_구간_끝으로_가고_열린_시도가_없다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())

    await store.update_attempt_processed(_attempt().as_processed({"schema_version": 1}))
    state = await store.find_state_by_note_id(NOTE)

    assert (state.progress, state.attempt) == (LiveProgressDto(NOTE, 3, None), None)


async def test_실패로_닫으면_watermark가_그대로이고_배달_횟수가_는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())

    await store.update_attempt_failed(_attempt().as_failed("TimeoutError"), advance_watermark=False)

    assert (await store.find_state_by_note_id(NOTE)).progress == LiveProgressDto(NOTE, 0, None)
    assert await store.count_deliveries_by_note_id(NOTE, 1) == 1
    assert await store.count_deliveries_by_note_id(NOTE, 4) == 0


async def test_서버가_받지_못한_실패는_배달_횟수에_들지_않는다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())

    await store.update_attempt_failed(
        _attempt().as_failed("LiveRetryableError"), advance_watermark=False
    )

    assert await store.count_deliveries_by_note_id(NOTE, 1) == 0


async def test_상한을_넘긴_실패는_watermark를_전진시키고_다시_들_시각을_남긴다(
    repository: RepositoryFixture,
) -> None:
    store, engine = repository
    later = NOW + timedelta(seconds=120)
    await store.save_started_attempt(_attempt(delivery_count=3))

    await store.update_attempt_failed(
        _attempt(delivery_count=3).as_failed("TimeoutError", next_attempt_at=later),
        advance_watermark=True,
    )

    assert (await store.find_by_note_id(NOTE)) == LiveProgressDto(NOTE, 3, None)
    with engine.connect() as connection:
        row = (
            connection.execute(
                text(
                    "SELECT status, delivery_count, next_attempt_at, finished_at "
                    "FROM live_context_attempts WHERE run_key = :run_key"
                ),
                {"run_key": str(RUN_1)},
            )
        ).one()
    assert (row.status, row.delivery_count, row.next_attempt_at, row.finished_at) == (
        "FAILED",
        3,
        later,
        NOW,
    )


async def test_닫힌_시도의_결과는_바꿀_수_없다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())

    with pytest.raises(ValueError):
        await store.update_attempt_failed(_attempt().as_failed("late"), advance_watermark=False)


async def test_watermark는_종료_경계를_넘을_수_없다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 2)
    await store.save_started_attempt(_attempt())

    with pytest.raises(ValueError):
        await store.update_attempt_processed(_attempt().as_processed())


async def test_DB_CHECK가_FAILED_없는_사유와_사유_있는_PROCESSED를_거부한다(
    repository: RepositoryFixture,
) -> None:
    _, engine = repository
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO live_context_progress (note_id, watermark_sequence, lane_status) "
                "VALUES (:note, 0, 'ACTIVE')"
            ),
            {"note": str(NOTE)},
        )
    for status, failure in (("FAILED", None), ("PROCESSED", "x")):
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO live_context_attempts (run_key, note_id, from_sequence, "
                        "to_sequence, status, failure, started_at) "
                        "VALUES (:run, :note, 1, 1, :status, :failure, now())"
                    ),
                    {
                        "run": str(RUN_2),
                        "note": str(NOTE),
                        "status": status,
                        "failure": failure,
                    },
                )


@pytest.mark.parametrize(
    "status",
    [
        LaneStatus.BLOCKED_AUTH,
        LaneStatus.BLOCKED_CONTRACT,
        LaneStatus.STOPPED_NOT_FOUND,
        LaneStatus.STOPPED_IDLE,
    ],
)
async def test_lane_block과_resume은_watermark_boundary_열린_시도를_보존한다(
    repository: RepositoryFixture, status: LaneStatus
) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt())

    blocked = await store.update_lane_blocked(NOTE, status=status, failure="lane 차단")
    resumed = await store.update_lane_active(NOTE)

    assert blocked == LiveProgressDto(NOTE, 0, 3, status, "lane 차단")
    assert resumed == LiveProgressDto(NOTE, 0, 3, LaneStatus.ACTIVE, None)
    assert (await store.find_state_by_note_id(NOTE)).attempt == _attempt()


async def test_인증_차단_lane만_기동_때_되살린다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.update_lane_blocked(NOTE, status=LaneStatus.BLOCKED_AUTH, failure="401")
    await store.update_lane_blocked(OTHER_NOTE, status=LaneStatus.BLOCKED_CONTRACT, failure="shape")

    assert await store.update_auth_blocked_lanes_active() == (NOTE,)
    assert (await store.find_by_note_id(OTHER_NOTE)).lane_status is LaneStatus.BLOCKED_CONTRACT  # type: ignore[union-attr]


async def test_멈춘_lane_은_밀린_회의에서_빠진다(repository: RepositoryFixture) -> None:
    """1 초 폴링과 목록 요청이 그 회의를 더는 따라가지 않습니다."""
    store, _ = repository
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())
    await store.update_lane_blocked(NOTE, status=LaneStatus.STOPPED_IDLE, failure="멈춤")

    assert NOTE not in await store.find_pending_note_ids()


async def test_워터마크가_읽은_그대로일_때만_멈춘_lane_으로_내린다(
    repository: RepositoryFixture,
) -> None:
    """읽은 뒤 다른 인스턴스가 진행한 회의를 낡은 상태로 내리지 않습니다."""
    store, _ = repository
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())
    progress = await store.find_by_note_id(NOTE)
    assert progress is not None
    watermark = progress.watermark_sequence

    stale = await store.update_lane_idle(NOTE, watermark - 1, "멈춤")
    stopped = await store.update_lane_idle(NOTE, watermark, "멈춤")

    assert (stale, stopped) == (False, True)


async def test_처리한_적_없는_회의도_멈춘_시간을_잴_시각이_있다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    progress = await store.find_by_note_id(NOTE)
    assert progress is not None and progress.last_progress_at is not None


async def test_pending은_밀린_진행과_열린_시도의_합집합이다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt(note_id=OTHER_NOTE, run_key=RUN_2, to_sequence=1))
    await store.update_attempt_processed(
        _attempt(note_id=OTHER_NOTE, run_key=RUN_2, to_sequence=1).as_processed()
    )
    await store.update_boundary(OTHER_NOTE, 1)

    assert await store.find_pending_note_ids() == (NOTE,)
    assert (await store.find_state_by_note_id(OTHER_NOTE)).attempt is None
    assert AttemptStatus.PROCESSED.is_open is False


async def test_대기_칸은_확인_시각이_되면_pending_에_들고_미루면_빠지고_닫으면_다시_안_든다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt(delivery_count=3))
    await store.update_attempt_failed(
        _attempt(delivery_count=3).as_failed("TimeoutError", next_attempt_at=NOW),
        advance_watermark=True,
    )

    due = (await store.find_pending_note_ids(), await store.find_waiting_attempts(NOTE, NOW))
    await store.update_relayed_attempts(NOW, (), {RUN_1: NOW + timedelta(minutes=5)})
    postponed = (await store.find_pending_note_ids(), await store.find_waiting_attempts(NOTE, NOW))
    await store.update_relayed_attempts(NOW, (RUN_1,), {})
    resolved = await store.find_waiting_attempts(NOTE, NOW + timedelta(hours=1))

    assert [len(ids) for ids, _ in (due, postponed)] == [1, 0]
    assert [len(rows) for _, rows in (due, postponed)] == [1, 0]
    assert resolved == ()


async def test_처리된_구간만_돌려준다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt(to_sequence=2))
    await store.update_attempt_processed(_attempt(to_sequence=2).as_processed())
    await store.save_started_attempt(_attempt(run_key=RUN_2, from_sequence=3, to_sequence=4))
    await store.update_attempt_failed(
        _attempt(run_key=RUN_2, from_sequence=3, to_sequence=4).as_failed("x"),
        advance_watermark=False,
    )

    assert await store.find_processed_ranges_by_note_id(NOTE) == ((1, 2),)


async def test_states는_여러_note를_한_번에_읽고_진행이_없는_note는_뺀다(
    repository: RepositoryFixture,
) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())
    await store.update_boundary(OTHER_NOTE, 0)

    states = await store.find_states_by_note_ids([NOTE, OTHER_NOTE, parse_tsid("01JEEEEEEEEEE")])

    assert set(states) == {NOTE, OTHER_NOTE}
    assert (states[NOTE].attempt is not None, states[OTHER_NOTE].attempt) == (True, None)


async def test_states는_다시_들_때가_된_대기_칸만_알린다(repository: RepositoryFixture) -> None:
    """잠그기 전 거르기가 이 표시로 재처리를 막지 않습니다. 때가 안 된 칸은 안 알립니다."""
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt(delivery_count=3))
    await store.update_attempt_failed(
        _attempt(delivery_count=3).as_failed("TimeoutError", next_attempt_at=NOW),
        advance_watermark=True,
    )

    due = (await store.find_states_by_note_ids([NOTE]))[NOTE].waiting_due
    await store.update_relayed_attempts(NOW, (), {RUN_1: NOW + timedelta(minutes=5)})
    postponed = (await store.find_states_by_note_ids([NOTE]))[NOTE].waiting_due
    single = (await store.find_state_by_note_id(NOTE)).waiting_due

    assert (due, postponed, single) == (True, False, False)


async def test_states는_때가_안_된_대기_칸이_다시_들_시각을_알린다(
    repository: RepositoryFixture,
) -> None:
    """할 일 없는 회의를 그 시각까지 다시 읽지 않아도 재처리를 놓치지 않습니다."""
    store, _ = repository
    later = NOW + timedelta(minutes=5)
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt(delivery_count=3))
    await store.update_attempt_failed(
        _attempt(delivery_count=3).as_failed("TimeoutError", next_attempt_at=later),
        advance_watermark=True,
    )

    state = (await store.find_states_by_note_ids([NOTE]))[NOTE]

    assert (state.waiting_due, state.next_waiting_at) == (False, later)


async def test_끝까지_처리한_회의만_색인_작업에_들고_표시하면_빠진다(
    repository: RepositoryFixture, indexing: LiveIndexDao
) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())
    await store.save_started_attempt(_attempt(note_id=OTHER_NOTE, run_key=RUN_2))
    await store.update_attempt_processed(_attempt(note_id=OTHER_NOTE, run_key=RUN_2).as_processed())

    due = await indexing.find_unindexed_notes(8)
    await indexing.update_indexed_at(NOTE, due[0].processed_at)

    assert [(note.note_id, note.boundary_sequence) for note in due] == [(NOTE, 3)]
    assert await indexing.find_unindexed_notes(8) == ()


async def test_표시보다_늦게_처리되면_다시_든다(
    repository: RepositoryFixture, indexing: LiveIndexDao
) -> None:
    store, _ = repository
    await store.update_boundary(NOTE, 3)
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())
    await indexing.update_indexed_at(NOTE, NOW - timedelta(seconds=1))

    assert [note.note_id for note in await indexing.find_unindexed_notes(8)] == [NOTE]


async def test_관계_판정받은_명제를_덧붙이고_집합으로_읽는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    _seed_progress(database.engine)
    await arrivals.save_judged(NOTE, ["01JEEEEEEEEEE"])

    await arrivals.save_judged(NOTE, ["01JEEEEEEEEEE", "01JFFFFFFFFFF"])

    assert await arrivals.find_judged_by_note_id(NOTE) == frozenset(
        {"01JEEEEEEEEEE", "01JFFFFFFFFFF"}
    )


def _seed_note(
    engine: Engine,
    note: Tsid = NOTE,
    *,
    boundary_sequence: int | None = None,
    lane_status: str = "ACTIVE",
    mark: int = 1,
    marked_at: str = "2026-10-06T00:00:00Z",
) -> None:
    """진행 행 하나와, 그 회의 색인에 열린 명제 둘·닫힌 명제 하나를 둡니다."""
    prefix = str(note)[:10]
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO live_context_progress (note_id, watermark_sequence, boundary_sequence, "
                "lane_status, lane_failure, relation_mark, relation_marked_at) "
                "VALUES (:note, 3, :boundary, :lane, :failure, :mark, :marked_at)"
            ),
            {
                "note": str(note),
                "boundary": boundary_sequence,
                "lane": lane_status,
                "failure": None if lane_status == "ACTIVE" else "멈춤",
                "mark": mark,
                "marked_at": marked_at,
            },
        )
        connection.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                "embedding_status, revision, kind, status, metadata) "
                "VALUES (:id, :note, 1, '본문', 'PENDING', 1, 'DECISION', :status, '{}')"
            ),
            [
                {"id": f"{prefix}EEE", "note": str(note), "status": "OPEN"},
                {"id": f"{prefix}FFF", "note": str(note), "status": "OPEN"},
                {"id": f"{prefix}GGG", "note": str(note), "status": "CLOSED"},
            ],
        )


_OPEN = ("01JAAAAAAAEEE", "01JAAAAAAAFFF")


async def test_판정_대기_회의의_판정_안_받은_열린_명제를_찾는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """닫힌 명제와 판정받은 명제는 빼고, 스냅숏을 읽을 자리(워터마크)·표시 번호와 함께 냅니다."""
    _seed_note(database.engine)
    await arrivals.save_judged(NOTE, [_OPEN[0]])

    found = await arrivals.find_unjudged_notes(8)

    assert found == (UnjudgedNoteDto(NOTE, 3, frozenset({_OPEN[1]}), 1),)


async def test_끝난_회의도_표시돼_있으면_끝난_회의로_찾는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """회의 끝의 남은 도착분을 끝까지 판정합니다(APP-922)."""
    _seed_note(database.engine, boundary_sequence=3)
    assert [note.ended for note in await arrivals.find_unjudged_notes(8)] == [True]


async def test_표시가_지워진_회의는_판정_안_받은_명제가_있어도_찾지_않는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """배포 때 표시하지 않은 지난 회의를 소급해 판정하지 않습니다."""
    _seed_note(database.engine, mark=0)
    assert await arrivals.find_unjudged_notes(8) == ()


async def test_lane_이_멈춘_회의는_찾지_않는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """서버가 노트를 모르거나 막힌 lane 은 스냅숏을 못 읽어 매 tick 실패만 되풀이합니다."""
    _seed_note(database.engine, lane_status="STOPPED_NOT_FOUND")
    assert await arrivals.find_unjudged_notes(8) == ()


async def test_다_판정한_대기_회의는_빈_명제로_찾는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """부르는 쪽이 판정 없이 표시만 지우게 합니다."""
    _seed_note(database.engine)
    await arrivals.save_judged(NOTE, list(_OPEN))
    assert [note.propositions for note in await arrivals.find_unjudged_notes(8)] == [frozenset()]


async def test_오래_기다린_회의부터_찾는다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """식별자 순이면 시각순 TSID 라 오래된 회의 하나가 뒤 회의를 매번 막습니다."""
    later = parse_tsid("01JBBBBBBBBBB")
    _seed_note(database.engine, marked_at="2026-10-06T00:00:10Z")
    _seed_note(database.engine, later, marked_at="2026-10-06T00:00:00Z")
    assert [note.note_id for note in await arrivals.find_unjudged_notes(8)] == [later, NOTE]


async def test_순서를_미룬_회의는_뒤로_간다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """물러나는 회의가 폴링 몫의 앞자리를 차지하지 않습니다."""
    later = parse_tsid("01JBBBBBBBBBB")
    _seed_note(database.engine, marked_at="2026-10-06T00:00:00Z")
    _seed_note(database.engine, later, marked_at="2026-10-06T00:00:10Z")

    await arrivals.defer_mark(NOTE)

    assert [note.note_id for note in await arrivals.find_unjudged_notes(8)] == [later, NOTE]


async def test_다_판정했으면_표시를_지운다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    _seed_note(database.engine)
    await arrivals.save_judged(NOTE, list(_OPEN))

    await arrivals.mark_drained(NOTE, 1)

    assert await arrivals.find_unjudged_notes(8) == ()


async def test_판정_안_받은_명제가_남았으면_표시를_안_지운다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    _seed_note(database.engine)
    await arrivals.mark_drained(NOTE, 1)
    assert len(await arrivals.find_unjudged_notes(8)) == 1


async def test_읽은_뒤_다시_표시됐으면_표시를_안_지운다(
    database: TransactionRunner, arrivals: RelationQueueDao
) -> None:
    """지우는 사이 들어온 새 명제를 잃지 않습니다."""
    _seed_note(database.engine, mark=2)
    await arrivals.save_judged(NOTE, list(_OPEN))

    await arrivals.mark_drained(NOTE, 1)

    assert len(await arrivals.find_unjudged_notes(8)) == 1


async def test_대기_회의_조회는_부분_색인을_탄다(database: TransactionRunner) -> None:
    """끝난 회의가 쌓여도 대기 회의만 훑습니다. 표가 작아도 순차 읽기를 끄면 색인을 쓸 수 있는지 봅니다."""
    progress = LiveProgressRecord
    statement = (
        select(progress.note_id)
        .where(
            fixed(progress.lane_status, LaneStatus.ACTIVE),
            progress.relation_mark > progress.relation_drained_mark,
        )
        .order_by(progress.relation_marked_at, progress.note_id)
        .limit(8)
    )
    compiled = statement.compile(database.engine, compile_kwargs={"literal_binds": True})
    with database.engine.begin() as connection:
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(row[0] for row in connection.execute(text(f"EXPLAIN {compiled}")))

    assert "ix_live_context_progress_relation_pending" in plan


_DECISION = ProposalDto(Tsid(1), 1, ProposalKind.DECISION, "결제 모듈을 옮깁니다", False, 1, 1)


def _relation_snapshot() -> LiveSnapshotDto:
    return LiveSnapshotDto(
        note_id=NOTE,
        meeting_ended=False,
        max_sequence=1,
        boundary_sequence=None,
        from_sequence=1,
        to_sequence=1,
        context_from_sequence=None,
        window=(),
        batch=(UtteranceDto(RUN_1, 1, "민수가 옮기기로 했습니다", None),),
        proposals=(_DECISION,),
    )


class _RecordingFlow(RelationFlow):
    def __init__(self) -> None:
        self.changes: list[ChangeDto] = []

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.changes += changes
        return None


class _GatedFlow(RelationFlow):
    """풀어 주기 전까지 끝나지 않습니다. 불린 횟수를 셉니다."""

    def __init__(self) -> None:
        self.entered = anyio.Event()
        self.release = anyio.Event()
        self.calls = 0

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        self.entered.set()
        await self.release.wait()
        return None


def _relation_service(database: TransactionRunner, flow: RelationFlow) -> LiveRelationService:
    return LiveRelationService(
        flow,
        cast(LiveRuns, None),
        RelationQueueDao(database),
        RelationClaimDao(database),
        notes_per_tick=8,
        lease_seconds=60,
        backoff_seconds=5,
        backoff_max_seconds=300,
        retry_window_seconds=3600,
        failure_limit=3,
    )


async def test_두_태스크가_같은_회의의_관계_흐름을_띄우면_판정은_한쪽만_한다(
    database: TransactionRunner,
) -> None:
    """태스크마다 프로세스가 달라 메모리의 실행 표시로는 못 막습니다. 판정 전에 DB 담당로 막습니다."""
    _seed_progress(database.engine)
    flow = _GatedFlow()
    first, second = _relation_service(database, flow), _relation_service(database, flow)
    snapshot = _relation_snapshot()

    async with first.open_slots():
        await first.start_relations(snapshot, ())
        with anyio.fail_after(5):
            await flow.entered.wait()
        # 둘째가 담당 없이 들어가면 풀어 주기 전까지 끝나지 않아 여기서 시간 초과로 실패합니다.
        with anyio.move_on_after(1):
            await second.start_relations(snapshot, ())
        flow.release.set()

    assert flow.calls == 1


async def test_회의에_열린_시도가_있으면_새_시도를_열지_않는다(
    repository: RepositoryFixture,
) -> None:
    """회의당 열린 시도 하나가 겹침 막이입니다. 다른 태스크는 여기서 멈춥니다."""
    store, _ = repository
    assert await store.save_started_attempt(_attempt())

    assert await store.save_started_attempt(AttemptDto(RUN_2, NOTE, 1, 1)) is False


async def test_시도를_닫으면_다음_시도를_연다(repository: RepositoryFixture) -> None:
    store, _ = repository
    await store.save_started_attempt(_attempt())
    await store.update_attempt_processed(_attempt().as_processed())

    assert await store.save_started_attempt(AttemptDto(RUN_2, NOTE, 2, 2)) is True


async def test_열린_시도는_연_시각과_함께_읽힌다(repository: RepositoryFixture) -> None:
    """오래됐는지로 죽은 태스크의 시도를 가립니다."""
    store, _ = repository
    await store.save_started_attempt(_attempt())

    state = await store.find_state_by_note_id(NOTE)

    assert state.attempt is not None and state.attempt.started_at is not None


async def test_담당에_막힌_신호의_끝점_변화는_다음_tick_에_다시_돈다(
    database: TransactionRunner,
) -> None:
    """폴링은 판정 안 받은 명제만 집어 끝점 변화를 다시 찾지 못합니다. 막힌 신호가 버리면 그 변화는 사라집니다."""
    _seed_progress(database.engine)
    holding, recording = _GatedFlow(), _RecordingFlow()
    first, second = _relation_service(database, holding), _relation_service(database, recording)
    correct = ChangeDto(1, Operation.CORRECT, _DECISION, None, None, ())

    async with first.open_slots():
        await first.start_relations(_relation_snapshot(), ())
        with anyio.fail_after(5):
            await holding.entered.wait()
        await second.start_relations(_relation_snapshot(), (correct,))
        holding.release.set()
    await second.tick()

    assert recording.changes == [correct]


async def test_시도를_연달아_세워도_열린_시도_색인과_맞춰_봅니다(
    repository: RepositoryFixture,
) -> None:
    """같은 연결에 같은 문장을 열 번 남짓 넘게 보내면 일반 계획을 씁니다. 그때도 `ON CONFLICT … WHERE` 가 부분 색인과 맞아야 합니다."""
    store, _ = repository
    notes = [parse_tsid(f"01JAAAAAAA{index:03d}") for index in range(30)]

    opened = [
        await store.save_started_attempt(_attempt(note_id=note, run_key=note)) for note in notes
    ]

    assert all(opened)
