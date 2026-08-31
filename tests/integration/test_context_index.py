"""후보 색인 — 실제 Postgres.

**같은 커서를 두 번 소비해도 결과가 같은가가 본론입니다.** 재기동 직후가 그 경로이고,
멱등이 아니면 근거가 겹쳐 쌓여 식별자 축이 같은 sequence 를 여러 번 셉니다.
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.candidate_feed import FeedEvidence, FeedRevision
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.context_index import EvidenceAddition
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    EvidenceRole,
)
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgContextIndex

NOTE = parse_tsid("0K9GVJT2C4Q2A")
CANDIDATE = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


class _FixedEmbeddings:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


def _revision(revision: int = 1, content: str = "금요일에 배포한다") -> FeedRevision:
    return FeedRevision(
        candidate_id=CANDIDATE,
        revision=revision,
        kind=CandidateKind.DECISION,
        status=CandidateStatus.OPEN,
        close_reason=None,
        content=content,
        created_sequence=3,
        evidence=(FeedEvidence(SEGMENT, 3, EvidenceRole.SUPPORTS),),
    )


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE candidate_index"))
        conn.execute(text("TRUNCATE transcript_units"))
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
                " VALUES (:n, 'BATCH', 1, 4, '금요일에 배포합시다')"
            ),
            {"n": str(NOTE)},
        )
    engine.dispose()
    yield schema


@pytest.fixture
async def index(empty: str) -> AsyncIterator[PgContextIndex]:
    engine = create_async_engine(empty)
    yield PgContextIndex(create_session_factory(engine), _FixedEmbeddings())
    await engine.dispose()


def _query(url: str, statement: str) -> list[tuple[object, ...]]:
    engine = create_engine(url)
    with engine.connect() as conn:
        rows = [tuple(row) for row in conn.execute(text(statement)).fetchall()]
    engine.dispose()
    return rows


async def test_후보를_그것이_태어난_배치에_잇습니다(index: PgContextIndex, empty: str) -> None:
    """apply 응답에 `candidateIds` 가 없어서 `createdSequence` 로 잇습니다."""
    await index.upsert_candidates(NOTE, [_revision()])

    assert _query(empty, "SELECT candidate_ids FROM transcript_units") == [([str(CANDIDATE)],)]


async def test_같은_revision을_두_번_받아도_배치_연결이_한_벌입니다(
    index: PgContextIndex, empty: str
) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.upsert_candidates(NOTE, [_revision()])

    assert _query(empty, "SELECT candidate_ids FROM transcript_units") == [([str(CANDIDATE)],)]


async def test_늦게_온_낮은_revision이_최신을_안_덮습니다(
    index: PgContextIndex, empty: str
) -> None:
    await index.upsert_candidates(NOTE, [_revision(2, "월요일로 미룬다")])
    await index.upsert_candidates(NOTE, [_revision(1, "금요일에 배포한다")])

    assert _query(empty, "SELECT revision, content FROM candidate_index") == [
        (2, "월요일로 미룬다")
    ]


async def test_content가_바뀌면_임베딩을_버립니다(index: PgContextIndex, empty: str) -> None:
    """옛 content 의 벡터를 물면 의미 축이 거짓말을 합니다."""
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    await index.upsert_candidates(NOTE, [_revision(2, "월요일로 미룬다")])

    assert _query(empty, "SELECT embedding IS NULL FROM candidate_index") == [(True,)]


async def test_content가_그대로면_이미_산_임베딩을_지킵니다(
    index: PgContextIndex, empty: str
) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    await index.upsert_candidates(NOTE, [_revision(2)])

    assert _query(empty, "SELECT embedding IS NULL FROM candidate_index") == [(False,)]


async def test_같은_근거를_두_번_더해도_한_번만_쌓입니다(index: PgContextIndex, empty: str) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    addition = EvidenceAddition(CANDIDATE, 1, (FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),))

    await index.add_evidence(NOTE, [addition])
    await index.add_evidence(NOTE, [addition])

    assert _query(empty, "SELECT evidence_sequences FROM candidate_index") == [([3, 9],)]


async def test_임베딩이_없는_후보와_배치를_같이_채웁니다(index: PgContextIndex, empty: str) -> None:
    await index.upsert_candidates(NOTE, [_revision()])

    filled = await index.fill_embeddings(NOTE, 10)

    assert filled == 2


async def test_이미_채운_행은_다시_안_삽니다(index: PgContextIndex) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    assert await index.fill_embeddings(NOTE, 10) == 0
