"""후보 색인 — 실제 Postgres.

**같은 커서를 두 번 소비해도 결과가 같은가가 본론입니다.** 재기동 직후가 그 경로이고,
멱등이 아니면 근거가 겹쳐 쌓여 식별자 축이 같은 sequence 를 여러 번 셉니다.
"""

from collections.abc import AsyncIterator, Iterator
from dataclasses import replace

import httpx
import openai
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.dto.candidate_feed import FeedEvidence, FeedRevision
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.context_index import (
    EmbeddingFill,
    EvidenceAddition,
    ShortlistProbe,
)
from heymoa.application.interfaces.live.errors import LiveAuthError
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
)
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgContextIndex, PgTranscriptIndex
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.policies.loading import load_policies
from tests.factories.policies import POOL

INDEXING = load_policies().indexing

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
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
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
def units_note(empty: str) -> str:
    """임베딩이 아직 없는 BATCH 행 하나만 있는 회의입니다."""
    engine = create_engine(empty)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units"
                " (note_id, kind, segment_ids, from_sequence, to_sequence, text)"
                " VALUES (:n, 'BATCH', ARRAY[:s], 1, 2, '배치 원문')"
            ),
            {"n": str(NOTE), "s": str(SEGMENT)},
        )
    engine.dispose()
    return empty


def _index(engine: AsyncEngine, embeddings: Embeddings) -> PgContextIndex:
    """정책이 정한 되살리기 폭으로 세웁니다."""
    return PgContextIndex(create_session_factory(engine), embeddings, INDEXING.revival_batches)


@pytest.fixture
async def index(empty: str) -> AsyncIterator[PgContextIndex]:
    engine = create_async_engine(empty, POOL)
    yield _index(engine, _FixedEmbeddings())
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


async def test_새_revision이_앞선_근거를_안_덮습니다(index: PgContextIndex, empty: str) -> None:
    """**색인이 원장보다 후퇴하면 안 됩니다.**

    AMEND 가 그 시점의 근거만 싣고 오면 대입으로는 앞서 쌓인 근거가 사라지고, 식별자
    축이 그 후보를 실제보다 오래된 것으로 잽니다.
    """
    await index.upsert_candidates(NOTE, [_revision()])
    amended = replace(
        _revision(2, "월요일로 미룬다"),
        evidence=(FeedEvidence(SEGMENT, 8, EvidenceRole.SUPPORTS),),
    )

    await index.upsert_candidates(NOTE, [amended])

    assert _query(empty, "SELECT evidence_sequences FROM candidate_index") == [([3, 8],)]


async def test_REAFFIRM으로_쌓인_근거가_upsert에서_안_겹칩니다(
    index: PgContextIndex, empty: str
) -> None:
    """REAFFIRM 이 더한 근거를 다음 revision 이 누적해 실어 옵니다. 그대로 이으면 두 벌입니다."""
    await index.upsert_candidates(NOTE, [_revision()])
    await index.add_evidence(
        NOTE,
        [EvidenceAddition(CANDIDATE, 1, (FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),))],
    )
    amended = replace(
        _revision(2, "월요일로 미룬다"),
        evidence=(
            FeedEvidence(SEGMENT, 3, EvidenceRole.SUPPORTS),
            FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),
        ),
    )

    await index.upsert_candidates(NOTE, [amended])

    assert _query(empty, "SELECT jsonb_array_length(evidence) FROM candidate_index") == [(2,)]


async def test_임베딩이_없는_후보와_배치를_같이_채웁니다(index: PgContextIndex, empty: str) -> None:
    await index.upsert_candidates(NOTE, [_revision()])

    fill = await index.fill_embeddings(NOTE, 10)

    assert fill.filled == 2


async def test_이미_채운_행은_다시_안_삽니다(index: PgContextIndex) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    assert await index.fill_embeddings(NOTE, 10) == EmbeddingFill(0, pending=False)


async def test_표면형_축은_배치_텍스트와_겹치는_후보를_높게_잽니다(
    index: PgContextIndex,
) -> None:
    other = parse_tsid("0K9GVJT2C4Q2D")
    await index.upsert_candidates(
        NOTE,
        [
            _revision(content="금요일에 배포한다"),
            replace(_revision(content="회의실을 옮긴다"), candidate_id=other),
        ],
    )

    measured = await index.measure(ShortlistProbe(NOTE, "금요일에 배포한다", None))
    surface = {item.candidate_id: item.surface for item in measured}

    assert surface[CANDIDATE] > surface[other]


async def test_임베딩이_없으면_의미_축이_비어_옵니다(index: PgContextIndex) -> None:
    """방금 생긴 후보의 정상 상태입니다. 두 축으로 서야 합니다."""
    await index.upsert_candidates(NOTE, [_revision()])

    measured = await index.measure(ShortlistProbe(NOTE, "배포", (0.1,) * 1536))

    assert measured[0].semantic is None


async def test_질의_임베딩이_없으면_의미_축을_안_잽니다(index: PgContextIndex) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    measured = await index.measure(ShortlistProbe(NOTE, "배포", None))

    assert measured[0].semantic is None


async def test_식별자_축은_가장_늦은_근거_sequence를_냅니다(index: PgContextIndex) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.add_evidence(
        NOTE,
        [EvidenceAddition(CANDIDATE, 1, (FeedEvidence(SEGMENT, 11, EvidenceRole.SUPPORTS),))],
    )

    measured = await index.measure(ShortlistProbe(NOTE, "배포", None))

    assert measured[0].last_evidence_sequence == 11


async def test_다른_회의의_후보는_안_섞입니다(index: PgContextIndex) -> None:
    other_note = parse_tsid("0K9GVJT2C4Q2E")
    await index.upsert_candidates(other_note, [_revision()])

    assert await index.measure(ShortlistProbe(NOTE, "배포", None)) == ()


async def test_한_페이지에_온_두_revision도_최신이_섭니다(
    index: PgContextIndex, empty: str
) -> None:
    """CREATE 뒤 AMEND 가 같은 drain 페이지에 실려 옵니다 — 묶음 한 번에 같은 후보가 둘입니다."""
    await index.upsert_candidates(
        NOTE, [_revision(1, "금요일에 배포한다"), _revision(2, "월요일로 미룬다")]
    )

    assert _query(empty, "SELECT revision, content FROM candidate_index") == [
        (2, "월요일로 미룬다")
    ]


async def test_담을_배치가_없어도_후보는_색인됩니다(index: PgContextIndex, empty: str) -> None:
    """**배치 기록이 실패한 구간이 그 경로입니다.** 이을 곳이 없다고 후보까지 잃으면 안 됩니다."""
    orphan = replace(_revision(), created_sequence=99)

    await index.upsert_candidates(NOTE, [orphan])

    assert _query(empty, "SELECT candidate_id FROM candidate_index") == [(str(CANDIDATE),)]


async def test_같은_페이지에서_revision이_전진해도_REAFFIRM_근거가_남습니다(
    index: PgContextIndex, empty: str
) -> None:
    """**한 페이지 안에서 CREATE 뒤에 AMEND 가 오면 행은 이미 rev2 입니다.**

    REAFFIRM 이 가리키는 것은 rev1 이라 `revision = 1` 로는 아무 행도 안 맞고, 그 근거가
    통째로 사라집니다. 식별자 축이 그 sequence 를 영영 모르게 됩니다.
    """
    await index.upsert_candidates(NOTE, [_revision(1), _revision(2, "월요일로 미룬다")])

    await index.add_evidence(
        NOTE,
        [EvidenceAddition(CANDIDATE, 1, (FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),))],
    )

    assert _query(empty, "SELECT evidence_sequences FROM candidate_index") == [([3, 9],)]


async def test_아직_모르는_revision의_근거는_안_붙입니다(index: PgContextIndex, empty: str) -> None:
    """색인이 rev1 인데 rev2 의 근거가 오면 우리가 못 본 revision 입니다."""
    await index.upsert_candidates(NOTE, [_revision(1)])

    await index.add_evidence(
        NOTE,
        [EvidenceAddition(CANDIDATE, 2, (FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),))],
    )

    assert _query(empty, "SELECT evidence_sequences FROM candidate_index") == [([3],)]


async def test_닫힌_후보도_재서_돌려줍니다(index: PgContextIndex) -> None:
    """**OPEN 만 내면 색인이 앞선 것과 밀린 것을 부르는 쪽이 못 가릅니다.**

    server 가 이미 닫은 후보를 snapshot 이 아직 OPEN 으로 싣고 있으면, 색인에 없는 것으로
    보여 '피드가 밀렸다' 로 오진됩니다. 처방이 정반대입니다.
    """
    closed = replace(
        _revision(2), status=CandidateStatus.CLOSED, close_reason=CloseReason.RETRACTED
    )
    await index.upsert_candidates(NOTE, [closed])

    measured = await index.measure(ShortlistProbe(NOTE, "배포", None))

    assert [(item.candidate_id, item.status) for item in measured] == [
        (CANDIDATE, CandidateStatus.CLOSED)
    ]


async def test_한도를_넘게_남으면_남은_것이_있다고_알립니다(empty: str) -> None:
    """**동결 판정이 이 값에 걸립니다.** 한도만 채우고 끝난 것으로 읽으면 나머지가
    영영 안 채워집니다."""
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _FixedEmbeddings())
    await index.upsert_candidates(
        NOTE,
        [
            replace(_revision(), candidate_id=parse_tsid("0K9GVJT2C4Q2D")),
            replace(_revision(), candidate_id=parse_tsid("0K9GVJT2C4Q2E")),
        ],
    )

    fill = await index.fill_embeddings(NOTE, 1)
    await engine.dispose()

    assert fill == EmbeddingFill(1, pending=True)


async def test_provider가_빈_응답을_줘도_남은_것을_알립니다(empty: str) -> None:
    """**채운 개수로 판정하면 여기서 0 이 "채울 것 없음" 이 됩니다.**"""

    class _Empty(_FixedEmbeddings):
        async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
            return []

    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Empty())
    await index.upsert_candidates(NOTE, [_revision()])

    fill = await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert fill == EmbeddingFill(0, pending=True)


async def test_비슷한_배치가_낳은_후보에_되살리기_순위를_답니다(
    index: PgContextIndex, empty: str
) -> None:
    """**배치의 `candidate_ids` 가 쓰이기만 하고 안 읽히던 자리입니다.**

    후보 본문이 AMEND 로 달라져도 그 후보를 낳은 순간의 전사는 지금 발화와 닮아 있습니다.
    """
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    measured = await index.measure(ShortlistProbe(NOTE, "배포", (0.1,) * 1536))

    assert measured[0].revival_place == 1


async def test_어느_배치에도_안_걸린_후보는_되살리기_순위가_없습니다(
    index: PgContextIndex, empty: str
) -> None:
    """재지도 않은 축이 순위를 바꾸면 안 됩니다."""
    other = parse_tsid("0K9GVJT2C4Q2F")
    await index.upsert_candidates(
        NOTE, [replace(_revision(), candidate_id=other, created_sequence=9)]
    )
    await index.fill_embeddings(NOTE, 10)

    measured = await index.measure(ShortlistProbe(NOTE, "배포", (0.1,) * 1536))

    assert measured[0].revival_place is None


@pytest.fixture
def two_batches(empty: str) -> str:
    """배치가 둘이고 각각 다른 후보를 낳은 회의입니다."""
    engine = create_engine(empty)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, from_sequence, to_sequence, text)"
                " VALUES (:n, 'BATCH', 5, 8, '수요일에 롤백합시다')"
            ),
            {"n": str(NOTE)},
        )
    engine.dispose()
    return empty


async def _revived(index: PgContextIndex) -> list[int | None]:
    """두 배치가 낳은 후보 둘을 색인하고 되살리기 순위만 뽑습니다."""
    await index.upsert_candidates(
        NOTE,
        [
            _revision(),
            replace(_revision(), candidate_id=parse_tsid("0K9GVJT2C4Q2D"), created_sequence=6),
        ],
    )
    await index.fill_embeddings(NOTE, 10)
    measured = await index.measure(ShortlistProbe(NOTE, "배포", (0.1,) * 1536))
    return [item.revival_place for item in measured]


async def test_정책이_정한_배치_수만큼_되살립니다(index: PgContextIndex, two_batches: str) -> None:
    """둘 다 정책의 폭(5) 안이라 두 후보가 순위를 받습니다."""
    places = await _revived(index)

    assert sorted(place for place in places if place is not None) == [1, 2]


async def test_배치_수를_넘는_배치는_안_봅니다(two_batches: str) -> None:
    """**상한이 안 걸리면 축이 아니라 전역 재정렬이 됩니다.** 폭을 좁히면 먼 배치가
    낳은 후보는 순위를 못 받습니다."""
    engine = create_async_engine(two_batches, POOL)
    index = PgContextIndex(create_session_factory(engine), _FixedEmbeddings(), 1)

    places = await _revived(index)
    await engine.dispose()

    assert len([place for place in places if place is not None]) == 1


async def test_질의_임베딩이_없으면_되살리기를_안_돕니다(index: PgContextIndex) -> None:
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)

    measured = await index.measure(ShortlistProbe(NOTE, "배포", None))

    assert measured[0].revival_place is None


class _Rejecting:
    """provider 가 결정적으로 거절합니다 — 초장문이 그 모양입니다."""

    def __init__(self, status: int = 400) -> None:
        self.calls: list[list[str]] = []
        self._status = status

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        raise _ProviderError(self._status)

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


class _ProviderError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class _RejectingThen:
    """묶음은 결정적으로 거절하고, 단건은 대본대로 답합니다.

    단건 격리 루프가 실패를 어떻게 가르는지 보는 자리입니다.
    """

    def __init__(self, *singles: BaseException | None) -> None:
        self.calls: list[list[str]] = []
        self._singles = list(singles)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if len(self.calls) == 1:
            raise _ProviderError(400)
        failure = self._singles.pop(0) if self._singles else None
        if failure is not None:
            raise failure
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


async def test_단건_인증_실패도_인증_갈래로_올립니다(empty: str) -> None:
    """**단건 루프가 삼키면 lane 이 안 서고 자격 증명 오류가 매 주기 되풀이됩니다.**"""
    engine = create_async_engine(empty, POOL)
    provider = _RejectingThen(_auth_error())
    index = _index(engine, provider)
    await index.upsert_candidates(NOTE, [_revision()])

    with pytest.raises(LiveAuthError):
        await index.fill_embeddings(NOTE, 10)
    await engine.dispose()


async def test_단건_일시_실패면_남은_행을_다음_주기로_넘깁니다(empty: str) -> None:
    """**429 를 무시하고 계속 두드리면 한 주기에 남은 행 수만큼 연타합니다.**

    이 회의에는 채울 행이 둘입니다 — 후보 하나와 `empty` 가 심은 배치 하나.
    """
    engine = create_async_engine(empty, POOL)
    provider = _RejectingThen(_ProviderError(429))
    index = _index(engine, provider)
    await index.upsert_candidates(NOTE, [_revision()])

    await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert len(provider.calls) == 2


async def test_단건_일시_실패는_포기로_안_남깁니다(empty: str) -> None:
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _RejectingThen(_ProviderError(429)))
    await index.upsert_candidates(NOTE, [_revision()])

    await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert _query(empty, "SELECT metadata ? 'embedding_abandoned' FROM candidate_index") == [
        (False,)
    ]


async def test_결정적_거절_뒤에도_남은_행을_계속_봅니다(empty: str) -> None:
    """**거절은 그 행만의 사정입니다.** 거기서 멈추면 멀쩡한 행이 다음 주기로 밀립니다."""
    engine = create_async_engine(empty, POOL)
    provider = _RejectingThen(_ProviderError(400), None)
    index = _index(engine, provider)
    await index.upsert_candidates(NOTE, [_revision()])

    fill = await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert (fill.filled, fill.abandoned) == (1, 1)


async def test_결정적_거절은_그_행을_포기로_남깁니다(empty: str) -> None:
    """**안 그러면 그 회의가 영원히 동결 안 되고 매 주기 유료 호출을 냅니다.**

    이 회의에는 채울 행이 둘입니다 — 후보 하나와 `empty` 가 심은 배치 하나.
    """
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Rejecting())
    await index.upsert_candidates(NOTE, [_revision()])

    fill = await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert fill.abandoned == 2


async def test_포기한_행은_남은_것으로_안_셉니다(empty: str) -> None:
    """동결 판정이 이 값에 걸립니다. 안 빼면 그 회의가 영영 안 끝납니다."""
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Rejecting())
    await index.upsert_candidates(NOTE, [_revision()])

    fill = await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert fill.pending is False


async def test_포기한_행을_다시_안_두드립니다(empty: str) -> None:
    """유료 호출입니다. 결정적 실패를 매 tick 되풀이하면 그대로 요금입니다."""
    engine = create_async_engine(empty, POOL)
    provider = _Rejecting()
    index = _index(engine, provider)
    await index.upsert_candidates(NOTE, [_revision()])
    await index.fill_embeddings(NOTE, 10)
    asked = len(provider.calls)

    await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert len(provider.calls) == asked


async def test_일시_실패는_포기로_안_남깁니다(empty: str) -> None:
    """429·5xx·연결은 다음 tick 이 다시 받습니다."""
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Rejecting(status=429))
    await index.upsert_candidates(NOTE, [_revision()])

    with pytest.raises(_ProviderError):
        await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert _query(empty, "SELECT embedding IS NULL FROM candidate_index") == [(True,)]


async def test_포기한_행은_커버리지를_미완으로_둡니다(units_note: str) -> None:
    """**재절단 텍스트는 절단이 달라 통과할 수 있습니다.** 커터가 전량을 자릅니다."""
    engine = create_async_engine(units_note, POOL)
    index = _index(engine, _Rejecting())
    await index.fill_embeddings(NOTE, 10)
    covered = await PgTranscriptIndex(
        create_session_factory(engine), _FixedEmbeddings()
    ).covered_by_live(str(NOTE), (str(SEGMENT),))
    await engine.dispose()

    assert covered is False


async def test_본문이_바뀌면_포기_표식을_지웁니다(empty: str) -> None:
    """**새 본문은 새로 시도합니다.**

    초장문으로 거절당한 후보가 정상 길이로 AMEND 돼도 표식이 남아 있으면 재시도 대상에서
    영구히 빠집니다 — 그 후보는 의미 축에 영영 안 섭니다.
    """
    engine = create_async_engine(empty, POOL)
    rejecting = _index(engine, _Rejecting())
    await rejecting.upsert_candidates(NOTE, [_revision()])
    await rejecting.fill_embeddings(NOTE, 10)

    healthy = _index(engine, _FixedEmbeddings())
    await healthy.upsert_candidates(NOTE, [_revision(2, "짧게 고친 내용")])
    fill = await healthy.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert _query(empty, "SELECT embedding IS NULL FROM candidate_index") == [(False,)]
    assert fill.filled == 1


async def test_본문이_그대로면_포기_표식을_지키습니다(empty: str) -> None:
    """같은 본문은 같은 답입니다. 표식을 지우면 매 주기 유료 호출이 다시 나갑니다."""
    engine = create_async_engine(empty, POOL)
    rejecting = _index(engine, _Rejecting())
    await rejecting.upsert_candidates(NOTE, [_revision()])
    await rejecting.fill_embeddings(NOTE, 10)

    await rejecting.upsert_candidates(NOTE, [_revision(2)])
    fill = await rejecting.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert fill.abandoned == 0


def _auth_error() -> openai.AuthenticationError:
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    return openai.AuthenticationError(
        "자격 증명이 거절당했습니다",
        response=httpx.Response(401, request=request),
        body=None,
    )


class _Unauthorized:
    """provider 가 자격 증명을 거절합니다 — 키가 틀렸거나 만료됐습니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        raise _auth_error()

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


async def test_인증_실패는_피드의_인증_갈래로_올립니다(empty: str) -> None:
    """**포기가 아니라 lane 을 세울 실패입니다.** 같은 자격 증명이라 dispatch 도 곧 같은 벽입니다."""
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Unauthorized())
    await index.upsert_candidates(NOTE, [_revision()])

    with pytest.raises(LiveAuthError):
        await index.fill_embeddings(NOTE, 10)
    await engine.dispose()


async def test_인증_실패는_포기로_안_남깁니다(empty: str) -> None:
    """**키를 고치면 같은 입력이 통과합니다.** 포기로 영속화하면 그 행이 영영 안 채워집니다."""
    engine = create_async_engine(empty, POOL)
    index = _index(engine, _Unauthorized())
    await index.upsert_candidates(NOTE, [_revision()])

    with pytest.raises(LiveAuthError):
        await index.fill_embeddings(NOTE, 10)
    await engine.dispose()

    assert _query(empty, "SELECT metadata ? 'embedding_abandoned' FROM candidate_index") == [
        (False,)
    ]
