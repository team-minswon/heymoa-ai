"""회의록 항목 색인 (APP-1462) — 실제 Postgres + pgvector.

임베딩 모델은 가짜입니다. 실제 호출은 과금됩니다.
"""

from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.meeting_record import MeetingRecordItemDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.persistence.search import MeetingRecordDao
from tests.doubles.database import database_for

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
NOTE = parse_tsid("0K9GVJT2C4Q30")
OTHER_NOTE = parse_tsid("0K9GVJT2C4Q31")
FIRST = parse_tsid("0K9GVJT2C4Q3B")
SECOND = parse_tsid("0K9GVJT2C4Q3C")
THIRD = parse_tsid("0K9GVJT2C4Q3D")

_PROPOSAL_VECTOR = [0.2] * 1536


class _Embeddings:
    model = "fixed-embedding"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.meanwhile: Callable[[], Awaitable[None]] | None = None
        """첫 호출이 답하기 전에 한 번 돕니다. 임베딩하는 사이 다른 따라잡기가 본문을 바꾼 사례입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        if self.meanwhile is not None:
            meanwhile, self.meanwhile = self.meanwhile, None
            await meanwhile()
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


def _item(item_id: Tsid, revision: int, content: str, note_id: Tsid = NOTE) -> MeetingRecordItemDto:
    return MeetingRecordItemDto(note_id, item_id, revision, content)


@pytest.fixture
async def index(schema: str) -> AsyncIterator[tuple[MeetingRecordDao, _Embeddings]]:
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE meeting_record_index, meeting_record_versions"))
        conn.execute(text("DELETE FROM candidate_index"))
    sync.dispose()
    database = database_for(schema)
    embeddings = _Embeddings()
    yield MeetingRecordDao(database, embeddings, 64), embeddings
    database.engine.dispose()


def _rows(schema: str) -> list[tuple[str, int, str, bool]]:
    sync = create_engine(schema)
    with sync.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT item_id, revision, content, embedding IS NOT NULL "
                "FROM meeting_record_index ORDER BY item_id"
            )
        ).all()
    sync.dispose()
    return [(item_id, revision, content, embedded) for item_id, revision, content, embedded in rows]


def _proposal(schema: str, candidate: int, content: str, model: str) -> None:
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                "embedding, embedding_model, revision, kind, status) VALUES "
                "(:id, :note, 1, :content, CAST(:vector AS vector), :model, 1, 'DECISION', 'OPEN')"
            ),
            {
                "id": str(Tsid(candidate)),
                "note": str(NOTE),
                "content": content,
                "vector": str(_PROPOSAL_VECTOR),
                "model": model,
            },
        )
    sync.dispose()


async def test_쓰고_판을_올리면_따라잡은_판과_임베딩이_남습니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, embeddings = index

    written = await store.apply_changes(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    await store.advance_version(PROJECT, 3)

    assert (written, await store.find_version(PROJECT), _rows(schema), embeddings.texts) == (
        True,
        3,
        [(str(FIRST), 1, "금요일에 배포한다", True)],
        ["금요일에 배포한다"],
    )


async def test_같은_쪽을_두_번_써도_행과_임베딩_호출이_늘지_않습니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, embeddings = index
    page = (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "담당은 민수"))

    await store.apply_changes(PROJECT, 3, page)
    await store.apply_changes(PROJECT, 3, page)

    assert (len(_rows(schema)), len(embeddings.texts)) == (2, 2)


async def test_더_새_판을_쓰기_시작했으면_옛_판의_늦은_쪽은_쓰지_않습니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, _ = index
    await store.apply_changes(PROJECT, 5, (_item(FIRST, 2, "새 문장"),))

    written = await store.apply_changes(PROJECT, 3, (_item(SECOND, 1, "옛 쪽"),))
    await store.advance_version(PROJECT, 3)

    assert (written, [row[0] for row in _rows(schema)], await store.find_version(PROJECT)) == (
        False,
        [str(FIRST)],
        None,
    )


async def test_저장된_것보다_옛_revision_은_덮지_않고_바뀐_revision_만_다시_삽니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, embeddings = index
    await store.apply_changes(PROJECT, 3, (_item(FIRST, 2, "고친 문장"),))

    await store.apply_changes(PROJECT, 4, (_item(FIRST, 1, "옛 문장"),))
    await store.apply_changes(PROJECT, 5, (_item(FIRST, 3, "또 고친 문장"),))

    assert (_rows(schema), embeddings.texts) == (
        [(str(FIRST), 3, "또 고친 문장", True)],
        ["고친 문장", "또 고친 문장"],
    )


async def test_같은_노트_명제와_문장과_모델이_같으면_그_벡터를_쓰고_나머지만_삽니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, embeddings = index
    _proposal(schema, 901, "금요일에 배포한다", embeddings.model)
    _proposal(schema, 902, "담당은 민수", "다른 모델")

    await store.apply_changes(
        PROJECT,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 1, "담당은 민수"),
            _item(THIRD, 1, "금요일에 배포한다", OTHER_NOTE),
        ),
    )

    sync = create_engine(schema)
    with sync.begin() as conn:
        reused = conn.execute(
            text(
                "SELECT embedding = CAST(:vector AS vector) FROM meeting_record_index "
                "WHERE item_id = :item"
            ),
            {"vector": str(_PROPOSAL_VECTOR), "item": str(FIRST)},
        ).scalar_one()
    sync.dispose()
    assert (reused, sorted(embeddings.texts)) == (True, ["금요일에 배포한다", "담당은 민수"])


async def test_임베딩하는_사이_본문이_바뀌면_옛_벡터를_쓰지_않고_다음에_채웁니다(
    index: tuple[MeetingRecordDao, _Embeddings], schema: str
) -> None:
    store, embeddings = index

    async def rewrite() -> None:
        sync = create_engine(schema)
        with sync.begin() as conn:
            conn.execute(
                text("UPDATE meeting_record_index SET content = '바뀐 문장', revision = 2")
            )
        sync.dispose()

    embeddings.meanwhile = rewrite
    await store.apply_changes(PROJECT, 3, (_item(FIRST, 1, "처음 문장"),))

    assert (_rows(schema), embeddings.texts) == (
        [(str(FIRST), 2, "바뀐 문장", True)],
        ["처음 문장", "바뀐 문장"],
    )


async def test_검색은_받은_노트_안의_항목만_잽니다(
    index: tuple[MeetingRecordDao, _Embeddings],
) -> None:
    store, _ = index
    await store.apply_changes(
        PROJECT,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 1, "금요일에 배포한다", OTHER_NOTE),
        ),
    )

    scores = await store.find_scores([str(NOTE)], "배포")
    empty = await store.find_scores([], "배포")

    assert ([(score.note_id, score.item_id) for score in scores], empty) == (
        [(NOTE, FIRST)],
        (),
    )
    assert scores[0].surface > 0 and scores[0].semantic is not None
