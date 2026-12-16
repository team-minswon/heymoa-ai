"""안건 확정의 두 표 — 실제 Postgres + pgvector.

확정 대기 회의를 고르는 조건, 회의마다 한 태스크만 확정하게 하는 담당, 안건 제목 색인의 증분 임베딩을 봅니다.
임베딩 모델은 가짜입니다. 실제 호출은 과금됩니다.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import insert, text

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.dto.live.dispatch import AttemptDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.agendas.settle_queue_dao import LinkQueueDao
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao
from heymoa.infrastructure.persistence.live.relation_progress_dao import RelationProgressDao
from heymoa.infrastructure.persistence.search.embeddings import EmbeddingStatus
from heymoa.infrastructure.persistence.search.records.proposal import ProposalIndexRecord
from tests.doubles.database import database_for

NOTE = parse_tsid("0K9GVJT2C4Q4A")
OTHER = parse_tsid("0K9GVJT2C4Q4B")
OWNER = parse_tsid("0K9GVJT2C4Q4C")
RIVAL = parse_tsid("0K9GVJT2C4Q4D")
BUDGET = parse_tsid("0K9GVJT2C4Q4E")
SCHEDULE = parse_tsid("0K9GVJT2C4Q4F")
HIRING = parse_tsid("0K9GVJT2C4Q4G")
EVERY = 8

_TRUNCATE = text(
    "TRUNCATE agenda_index, agenda_settle_progress, live_context_attempts, live_context_progress"
)
_DROP_INDEXED = text("DELETE FROM candidate_index WHERE note_id IN (:note, :other)").bindparams(
    note=str(NOTE), other=str(OTHER)
)


@pytest.fixture
def database(migrated: str) -> Iterator[TransactionRunner]:
    made = database_for(migrated)
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
        connection.execute(_DROP_INDEXED)
    yield made
    with made.engine.begin() as connection:
        connection.execute(_TRUNCATE)
        connection.execute(_DROP_INDEXED)
    made.engine.dispose()


@pytest.fixture
def queue(database: TransactionRunner) -> LinkQueueDao:
    return LinkQueueDao(database)


def _meeting(
    database: TransactionRunner,
    note_id: Tsid,
    processed: int,
    *,
    boundary: int | None = None,
    lane: str = "ACTIVE",
    failed: int = 0,
    indexed: bool = False,
) -> None:
    """실시간 lane 이 묶음 `processed` 개를 처리로, `failed` 개를 실패로 닫은 회의입니다."""
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO live_context_progress (note_id, watermark_sequence, "
                "boundary_sequence, lane_status, lane_failure, processed_at, indexed_at) "
                "VALUES (:note, :watermark, :boundary, :lane, :failure, now(), "
                "CASE WHEN :indexed THEN now() END)"
            ),
            {
                "note": str(note_id),
                "watermark": processed + failed,
                "boundary": boundary,
                "lane": lane,
                "failure": None if lane == "ACTIVE" else "x",
                "indexed": indexed,
            },
        )
        for sequence in range(1, processed + failed + 1):
            done = sequence <= processed
            connection.execute(
                text(
                    "INSERT INTO live_context_attempts (run_key, note_id, from_sequence, "
                    "to_sequence, status, failure, started_at, finished_at) "
                    "VALUES (:run, :note, :seq, :seq, :status, :failure, now(), now())"
                ),
                {
                    "run": f"{str(note_id)[:10]}{sequence:03d}",
                    "note": str(note_id),
                    "seq": sequence,
                    "status": "PROCESSED" if done else "FAILED",
                    "failure": None if done else "x",
                },
            )


async def _relation_cursor(database: TransactionRunner, batches: int) -> None:
    """관계 thread 가 `batches` 묶음까지 반영했다고 남깁니다."""
    await RelationProgressDao(database).record_relation_advance(NOTE, new_tsid(), batches, [], 0)


async def _due(queue: LinkQueueDao) -> list[Tsid]:
    return [note.note_id for note in await queue.find_due_notes(EVERY, EVERY, 8)]


async def _released(queue: LinkQueueDao) -> None:
    """연결 진행 행을 만들고 담당은 놓습니다. 담당이 살아 있으면 커서와 무관하게 대기에서 빠집니다."""
    await queue.claim(NOTE, OWNER, 60)
    await queue.unclaim(NOTE, OWNER)


async def test_처리한_묶음이_주기만큼_쌓이면_확정_대기다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY)

    assert await _due(queue) == [NOTE]


async def test_주기에_하나_모자라면_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY - 1)

    assert await _due(queue) == []


async def test_실패로_닫은_묶음은_세지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY - 1, failed=1)

    assert await _due(queue) == []


async def test_끝난_회의는_마지막_묶음이_색인되기_전엔_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY + 1, boundary=EVERY + 1)

    assert await _due(queue) == []


async def test_끝난_회의는_색인되면_주기와_무관하게_마무리_대기다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, 1, boundary=1, indexed=True)

    assert [(n.note_id, n.ended) for n in await queue.find_due_notes(EVERY, EVERY, 8)] == [
        (NOTE, True)
    ]


async def test_마무리한_회의는_다시_고르지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, 1, boundary=1, indexed=True)
    await queue.mark_closed(NOTE)

    assert await _due(queue) == []


async def test_멈춘_lane_의_회의는_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY, lane="BLOCKED_AUTH")

    assert await _due(queue) == []


async def test_확정을_남기면_다음_주기까지_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY * 2 - 1)
    await _released(queue)
    await _relation_cursor(database, EVERY)
    await queue.mark_settled_batches(NOTE, EVERY)

    assert await _due(queue) == []


async def test_남이_맡은_회의는_대기에서_빠진다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """맡은 회의가 한 tick 의 자리를 다 차지하면 그 뒤 회의가 담당 만료까지 밀립니다."""
    _meeting(database, NOTE, EVERY)
    await queue.claim(NOTE, OWNER, 60)

    assert await _due(queue) == []


async def test_남이_잡은_담당이_살아_있으면_못_잡는다(queue: LinkQueueDao) -> None:
    await queue.claim(NOTE, OWNER, 60)

    assert await queue.claim(NOTE, RIVAL, 60) is False


async def test_남이_잡은_담당이_지나면_넘겨받는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """확정 도중 죽은 태스크의 회의가 영영 묶이지 않아야 합니다."""
    await queue.claim(NOTE, OWNER, 60)
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE agenda_settle_progress "
                "SET lease_expires_at = now() - interval '1 second' WHERE note_id = :note"
            ),
            {"note": str(NOTE)},
        )

    assert await queue.claim(NOTE, RIVAL, 60) is True


async def test_담당이_아닌_쪽의_놓기는_담당을_풀지_않는다(queue: LinkQueueDao) -> None:
    await queue.claim(NOTE, OWNER, 60)
    await queue.unclaim(NOTE, RIVAL)

    assert await queue.claim(NOTE, RIVAL, 60) is False


async def test_담당이_놓으면_바로_다른_태스크가_잡는다(queue: LinkQueueDao) -> None:
    await queue.claim(NOTE, OWNER, 60)
    await queue.unclaim(NOTE, OWNER)

    assert await queue.claim(NOTE, RIVAL, 60) is True


class _Embeddings:
    model = "fixed-embedding"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.down = False

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.down:
            raise RuntimeError("embedding down")
        self.texts.extend(texts)
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


@pytest.fixture
def index(database: TransactionRunner) -> tuple[AgendaIndexDao, _Embeddings]:
    embeddings = _Embeddings()
    return AgendaIndexDao(database, embeddings), embeddings


def _agendas(*titled: tuple[Tsid, str], as_of: int = 1) -> NoteAgendasDto:
    return NoteAgendasDto(
        as_of, tuple(AgendaDto(agenda_id, None, title, False, ()) for agenda_id, title in titled)
    )


def _rows(database: TransactionRunner, note_id: Tsid) -> dict[str, bool]:
    """색인 행의 안건 id → 벡터가 있는가."""
    with database.engine.connect() as connection:
        rows = connection.execute(
            text("SELECT agenda_id, embedding IS NOT NULL FROM agenda_index WHERE note_id = :n"),
            {"n": str(note_id)},
        )
        return {row[0]: row[1] for row in rows}


async def test_같은_제목은_다시_임베딩하지_않는다(
    index: tuple[AgendaIndexDao, _Embeddings],
) -> None:
    store, embeddings = index
    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), (SCHEDULE, "일정")))

    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), (SCHEDULE, "일정 조정")))

    assert embeddings.texts == ["예산", "일정", "일정 조정"]


async def test_확정에서_사라진_안건은_색인에서_지운다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    store, _ = index
    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), (SCHEDULE, "일정")))

    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    assert set(_rows(database, NOTE)) == {str(BUDGET)}


async def test_안건이_다_사라지면_그_회의의_색인이_빈다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    store, _ = index
    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    await store.save_titles(NOTE, _agendas())

    assert _rows(database, NOTE) == {}


async def test_한_회의를_맞춰도_다른_회의의_색인은_남는다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    store, _ = index
    await store.save_titles(OTHER, _agendas((HIRING, "채용")))

    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    assert set(_rows(database, OTHER)) == {str(HIRING)}


async def test_임베딩이_실패해도_제목은_벡터_없이_남는다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    store, embeddings = index
    embeddings.down = True

    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    assert _rows(database, NOTE) == {str(BUDGET): False}


async def test_벡터_없이_남은_제목은_다음_쓰기가_다시_임베딩한다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    store, embeddings = index
    embeddings.down = True
    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))
    embeddings.down = False

    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    assert _rows(database, NOTE) == {str(BUDGET): True}


async def test_id_없는_새_안건은_색인하지_않는다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    """server 가 id 를 매기기 전의 안건은 검색 결과로 가리킬 수 없습니다."""
    store, _ = index
    fresh = NoteAgendasDto(1, (AgendaDto(None, "new-1", "새 안건", False, ()),))

    await store.save_titles(NOTE, fresh)

    assert _rows(database, NOTE) == {}


async def test_검색은_범위_안의_회의만_돌려준다(
    index: tuple[AgendaIndexDao, _Embeddings],
) -> None:
    store, _ = index
    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))
    await store.save_titles(OTHER, _agendas((HIRING, "채용")))

    found = await store.find_similar(NoteScopeVo((str(NOTE),)), "예산", 10)

    assert [each.note_id for each in found] == [str(NOTE)]


async def test_벡터_없는_제목은_검색에_나오지_않는다(
    index: tuple[AgendaIndexDao, _Embeddings],
) -> None:
    store, embeddings = index
    embeddings.down = True
    await store.save_titles(NOTE, _agendas((BUDGET, "예산")))

    assert await store.find_similar(NoteScopeVo((str(NOTE),)), "예산", 10) == []


async def test_늦게_닿은_옛_묶음은_새_색인을_덮지_않는다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    """회의 중 쓰기의 임베딩이 늦어 회의 뒤 쓰기보다 나중에 닿아도 회의 뒤 안건이 남습니다."""
    store, _ = index
    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), as_of=20))

    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), (SCHEDULE, "일정"), as_of=10))

    assert set(_rows(database, NOTE)) == {str(BUDGET)}


async def test_안건이_다_사라진_새_묶음_뒤에도_옛_묶음은_되살아나지_않는다(
    database: TransactionRunner, index: tuple[AgendaIndexDao, _Embeddings]
) -> None:
    """최신 묶음이 「안건 없음」이어도 그 순서 표식이 남아, 늦게 닿은 옛 제목을 다시 넣지 않습니다."""
    store, _ = index
    await store.save_titles(NOTE, _agendas(as_of=20))

    await store.save_titles(NOTE, _agendas((BUDGET, "예산"), as_of=10))

    assert _rows(database, NOTE) == {}


async def test_늦게_끝난_일꾼은_진행을_되돌리지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """담당이 만료된 사이 다른 일꾼이 더 뒤까지 남겼으면, 먼저 시작한 일꾼의 기록이 그것을 덮지 않습니다."""
    _meeting(database, NOTE, EVERY * 2)
    await _released(queue)
    await _relation_cursor(database, EVERY * 2)
    await queue.mark_settled_batches(NOTE, EVERY * 2)

    await queue.mark_settled_batches(NOTE, EVERY)

    assert await _due(queue) == []


def _indexed(database: TransactionRunner, note_id: Tsid, status: str) -> None:
    """회의의 명제 하나가 색인에 들어가 임베딩 `status` 에 있습니다."""
    with database.engine.begin() as connection:
        connection.execute(
            insert(ProposalIndexRecord).values(
                candidate_id=str(new_tsid()),
                note_id=str(note_id),
                created_sequence=1,
                content="예산을 줄인다",
                embedding_status=status,
                revision=1,
                kind="DECISION",
                status="OPEN",
            )
        )


async def test_임베딩을_기다리는_명제가_있는_회의는_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """관계 후보 검색이 의미 축 없이 서지 않게 임베딩이 끝난 뒤에 고릅니다."""
    _meeting(database, NOTE, EVERY)
    _indexed(database, NOTE, EmbeddingStatus.PENDING)

    assert await _due(queue) == []


async def test_임베딩이_끝난_명제만_있으면_대기다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY)
    _indexed(database, NOTE, EmbeddingStatus.EMBEDDED)

    assert await _due(queue) == [NOTE]


async def test_다른_회의의_임베딩_대기는_이_회의를_막지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY)
    _indexed(database, OTHER, EmbeddingStatus.PENDING)

    assert await _due(queue) == [NOTE]


async def test_안건은_반영했어도_관계_주기가_차면_대기다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY)
    await _released(queue)
    await queue.mark_settled_batches(NOTE, EVERY)

    assert await _due(queue) == [NOTE]


async def test_관계는_반영했어도_안건_주기가_차면_대기다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY)
    await _released(queue)
    await _relation_cursor(database, EVERY)

    assert await _due(queue) == [NOTE]


async def test_관계_커서도_뒤로_가지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    _meeting(database, NOTE, EVERY * 2)
    await _released(queue)
    await queue.mark_settled_batches(NOTE, EVERY * 2)
    await _relation_cursor(database, EVERY * 2)

    await _relation_cursor(database, EVERY)

    assert await _due(queue) == []


async def test_담당이_만료된_회의는_다시_대기에_든다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """도중에 죽은 태스크의 회의를 다른 태스크가 고를 수 있어야 넘겨받습니다."""
    _meeting(database, NOTE, EVERY)
    await queue.claim(NOTE, OWNER, 60)
    _expire(database, NOTE)

    assert await _due(queue) == [NOTE]


async def test_끝난_회의도_마지막_묶음까지_처리하기_전엔_마무리_대기가_아니다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """end 가 찍혀도 boundary 까지 처리하지 않았으면 남은 묶음이 아직 안 왔습니다."""
    _meeting(database, NOTE, 1, boundary=EVERY, indexed=True)

    assert await _due(queue) == []


async def test_담당을_넘겨받으면_옛_담당은_늘리지_못한다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """만료 뒤 넘겨받은 회의에 옛 태스크가 적용하지 못하게 합니다."""
    await queue.claim(NOTE, OWNER, 60)
    _expire(database, NOTE)
    await queue.claim(NOTE, RIVAL, 60)

    assert await queue.extend_claim(NOTE, OWNER, 60) is False


def _expire(database: TransactionRunner, note_id: Tsid) -> None:
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE agenda_settle_progress "
                "SET lease_expires_at = now() - interval '1 second' WHERE note_id = :note"
            ),
            {"note": str(note_id)},
        )


async def test_고른_회의에는_남은_끝점_변화_수가_실린다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """끝난 회의는 이 수만 남아도 관계를 마무리합니다. 안 실리면 남은 변화가 원장에 안 갑니다."""
    _meeting(database, NOTE, 1, boundary=1, indexed=True)
    attempt = AttemptDto(new_tsid(), NOTE, 2, 2)
    assert await LiveProgressDao(database).save_started_attempt(attempt)
    await RelationProgressDao(database).save_endpoint_changes(
        attempt, [EndpointChangeDto("A", EndpointChange.AMEND, ProposalKind.DECISION, 1)]
    )

    assert [n.pending_endpoint_changes for n in await queue.find_due_notes(EVERY, EVERY, 8)] == [1]


async def test_닫힌_명제의_임베딩_대기는_연결을_막지_않는다(
    database: TransactionRunner, queue: LinkQueueDao
) -> None:
    """연결은 열린 명제만 씁니다. 닫힌 명제 하나가 PENDING 으로 남아도 회의 전체가 멈추면 안 됩니다."""
    _meeting(database, NOTE, EVERY)
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                "embedding_status, revision, kind, status) "
                "VALUES (:id, :note, 1, '본문', 'PENDING', 1, 'DECISION', 'CLOSED')"
            ),
            {"id": f"C{str(NOTE)[1:]}", "note": str(NOTE)},
        )

    assert await _due(queue) == [NOTE]
