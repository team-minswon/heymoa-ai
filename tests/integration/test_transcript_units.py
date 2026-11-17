"""표준 단위 기록 — 실제 Postgres.

**같은 구간을 두 번 적어도 행이 한 벌인가가 본론입니다.** apply 재전송과 복구가 실제로
그 경로이고, 두 벌이 들어가면 검색이 같은 말을 두 번 냅니다.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.live import UtteranceDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.search.transcript_units import BatchUnitDto
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.transcript.segment import TranscriptSegmentVo
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo
from heymoa.infrastructure.persistence.search import (
    ProposalIndexDao,
    TranscriptIndexDao,
    TranscriptUnitDao,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.database import database_for

REVIVAL_BATCHES = load_policies().indexing.revival_batches

NOTE = parse_tsid("0K9GVJT2C4Q2A")
CANDIDATE = parse_tsid("0K9GVJT2C4Q2D")


class _FixedEmbeddings:
    model = "fixed-embedding"

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 1536 for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


TAIL = parse_tsid("0K9GVJT2C4Q2F")
MIDDLE = parse_tsid("0K9GVJT2C4Q2G")


def _chunk(body: str) -> TranscriptUnitVo:
    return TranscriptUnitVo(
        (TranscriptSegmentVo(segment_id=SEGMENT, text=body, start_ms=0, end_ms=1),)
    )


def _unit(
    text_body: str = "금요일에 배포합니다",
    *,
    from_sequence: int = 1,
    to_sequence: int = 2,
    segment: Tsid = SEGMENT,
) -> BatchUnitDto:
    return BatchUnitDto(
        note_id=NOTE,
        run_key="0K9GVJT2C4Q2B",
        from_sequence=from_sequence,
        to_sequence=to_sequence,
        segments=(
            UtteranceDto(
                segment_id=segment, sequence=from_sequence, text=text_body, started_at_ms=1500
            ),
        ),
        start_ms=1500,
    )


def _revision() -> ProposalDto:
    """`_unit()` 이 적는 구간(1..2) 안에서 태어난 후보입니다."""
    return ProposalDto(
        id=CANDIDATE,
        revision=1,
        kind=ProposalKind.DECISION,
        content="금요일에 배포한다",
        closed=False,
        created_sequence=2,
        last_evidence_sequence=2,
    )


async def _covered(url: str, segment_ids: tuple[str, ...] = (str(SEGMENT),)) -> bool:
    database = database_for(url)
    index = TranscriptIndexDao(database, _FixedEmbeddings())
    try:
        return await index.exists_covering_batches(str(NOTE), segment_ids)
    finally:
        database.engine.dispose()


def _fill_embeddings(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE transcript_units SET embedding = CAST(:vector AS vector)"),
            {"vector": str([0.1] * 1536)},
        )
    engine.dispose()


@pytest.fixture
def empty(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        conn.execute(text("TRUNCATE candidate_index"))
    engine.dispose()
    yield schema


@pytest.fixture
async def units(empty: str) -> AsyncIterator[TranscriptUnitDao]:
    database = database_for(empty)
    yield TranscriptUnitDao(database)
    database.engine.dispose()


async def test_먼저_색인된_후보를_배치_삽입이_잇습니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    """**피드 tick 이 apply 와 배치 삽입 사이에 끼는 경쟁입니다.**

    피드가 먼저 돌면 이을 배치가 아직 없어 링크가 0행을 갱신하고 커서만 앞섭니다. 삽입
    쪽이 안 이으면 그 후보는 되살리기 축에 영영 안 걸립니다 — 어느 쪽이 늦게 와도 남은
    쪽이 연결을 완성해야 합니다.
    """
    database = database_for(empty)
    index = ProposalIndexDao(database, _FixedEmbeddings(), REVIVAL_BATCHES)
    await index.upsert_all(NOTE, [_revision()])

    await units.save_batch(_unit())
    database.engine.dispose()

    engine_sync = create_engine(empty)
    with engine_sync.connect() as conn:
        linked = conn.execute(text("SELECT candidate_ids FROM transcript_units")).scalar_one()
    engine_sync.dispose()

    assert linked == [str(CANDIDATE)]


def _chunk_row(url: str) -> None:
    """분석 Job 이 커터로 교체한 뒤의 모습입니다 — 그 노트의 정본은 CHUNK 입니다."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO transcript_units (note_id, kind, text,"
                " candidate_ids, metadata) VALUES (:n, 'CHUNK', '조각 원문',"
                " ARRAY[]::text[], '{}'::jsonb)"
            ),
            {"n": str(NOTE)},
        )
    engine.dispose()


async def test_재색인이_잠금을_쥐면_기록이_기다립니다(units: TranscriptUnitDao, empty: str) -> None:
    """**가시성 검사만으로는 미커밋 창을 못 막습니다.**

    `reindex` 가 옛 행을 지우고 새 조각을 넣는 사이는 아직 커밋 전이라, 그때 들어온
    배치는 CHUNK 를 못 보고 통과합니다. 같은 per-note 잠금을 잡아야 둘이 한 줄로 섭니다.
    """
    blocker = create_engine(empty)
    with blocker.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:n))"), {"n": str(NOTE)})

        with pytest.raises(TimeoutError):
            await asyncio.wait_for(units.save_batch(_unit()), timeout=0.5)
    blocker.dispose()


async def test_CHUNK가_정본이면_늦은_배치를_안_넣습니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    """**분석 Job 의 교체와 늦은 apply 가 경합합니다.**

    교체 뒤에 배치가 들어가면 그 노트의 전사가 두 벌 검색됩니다. 분석 단계로 넘어간
    회의에는 배치의 소비자가 없으므로(되살리기는 live 전용, 검색은 CHUNK 가 전량 커버)
    안 넣는 쪽이 맞습니다.
    """
    _chunk_row(empty)

    await units.save_batch(_unit())

    engine = create_engine(empty)
    with engine.connect() as conn:
        kinds = conn.execute(text("SELECT kind FROM transcript_units")).scalars().all()
    engine.dispose()

    assert kinds == ["CHUNK"]


async def test_CHUNK에_밀린_기록은_안_남겼다고_답합니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    """부르는 쪽이 실패와 갈라 관측할 수 있어야 합니다 — 오류가 아니라 사유입니다."""
    _chunk_row(empty)

    assert await units.save_batch(_unit()) is False


async def test_배치를_남겼으면_남겼다고_답합니다(units: TranscriptUnitDao) -> None:
    assert await units.save_batch(_unit()) is True


async def test_배치를_연달아_남겨도_배치_구간_색인과_맞춰_봅니다(units: TranscriptUnitDao) -> None:
    """같은 연결에 같은 문장을 열 번 남짓 넘게 보내면 일반 계획을 씁니다. 그때도 `ON CONFLICT … WHERE` 가 부분 색인과 맞아야 합니다."""
    recorded = [
        await units.save_batch(_unit(from_sequence=start, to_sequence=start))
        for start in range(1, 31)
    ]

    assert all(recorded)


async def test_배치를_임베딩_없이_먼저_세웁니다(units: TranscriptUnitDao, empty: str) -> None:
    await units.save_batch(_unit())

    engine = create_engine(empty)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT note_id, kind, from_sequence, to_sequence, text,"
                " embedding IS NULL, run_key FROM transcript_units"
            )
        ).one()
    engine.dispose()

    assert tuple(row) == (
        str(NOTE),
        "BATCH",
        1,
        2,
        "금요일에 배포합니다",
        True,
        "0K9GVJT2C4Q2B",
    )


async def test_배치의_시작_시각을_같이_남깁니다(units: TranscriptUnitDao, empty: str) -> None:
    """**검색 렌더러가 이 값을 씁니다.** 없으면 그 배치가 `[00:00]` 으로 나옵니다."""
    await units.save_batch(_unit())

    engine = create_engine(empty)
    with engine.connect() as conn:
        start_ms = conn.execute(text("SELECT start_ms FROM transcript_units")).scalar_one()
    engine.dispose()

    assert start_ms == 1500


async def test_되돌린_옛_앱이_읽는_칸에도_같이_씁니다(units: TranscriptUnitDao, empty: str) -> None:
    """`segment_ids` 와 `metadata.start_ms` 는 새 앱이 안 읽지만, 앱만 되돌리는 배포에서
    옛 앱의 검색 시각과 덮임 판정이 이 칸에 걸립니다 (`deploy/README.md`)."""
    await units.save_batch(_unit())

    engine = create_engine(empty)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT segment_ids, metadata->>'start_ms' FROM transcript_units")
        ).one()
    engine.dispose()

    assert (len(row[0]) > 0, row[1]) == (True, "1500")


async def test_같은_구간을_두_번_적어도_행은_한_벌입니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    await units.save_batch(_unit())
    await units.save_batch(_unit("다시 보낸 같은 구간"))

    engine = create_engine(empty)
    with engine.connect() as conn:
        texts = conn.execute(text("SELECT text FROM transcript_units")).scalars().all()
    engine.dispose()

    assert texts == ["금요일에 배포합니다"]


async def test_전사_segment를_모두_덮으면_커터를_건너뜁니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    await units.save_batch(_unit(from_sequence=1, to_sequence=2))
    await units.save_batch(_unit("꼬리 구간", from_sequence=3, to_sequence=5, segment=TAIL))
    _fill_embeddings(empty)

    assert await _covered(empty, (str(SEGMENT), str(TAIL))) is True


async def test_꼬리_배치가_빠지면_커터가_돕니다(units: TranscriptUnitDao, empty: str) -> None:
    """**sequence 연속성만 보면 회의 꼬리가 조용히 사라집니다.**

    마지막 배치의 기록이 실패하면 남은 구간은 1 부터 빈틈없이 이어집니다. 전사가 거기서
    안 끝나는데 끝을 안 보면 덮은 것으로 판정하고, 꼬리 발화가 어느 색인에도 안 남습니다.
    분석 lane 의 전사에는 sequence 가 없어 **끝은 id 로만 알 수 있습니다.**
    """
    await units.save_batch(_unit(from_sequence=1, to_sequence=2))

    assert await _covered(empty, (str(SEGMENT), str(TAIL))) is False


async def test_가운데_배치가_빠져도_커터가_돕니다(units: TranscriptUnitDao, empty: str) -> None:
    """**복구 경로로 끝난 배치가 이 구멍을 냅니다.**

    `recover` 에는 snapshot 이 없어 단위 행이 안 남습니다. 구멍이 있으면 커터가 전량을
    덮으므로 중복도 공백도 없습니다.
    """
    await units.save_batch(_unit(from_sequence=1, to_sequence=2))
    await units.save_batch(_unit("꼬리 구간", from_sequence=5, to_sequence=6, segment=TAIL))

    assert await _covered(empty, (str(SEGMENT), str(MIDDLE), str(TAIL))) is False


async def test_전사가_비면_덮은_것으로_보지_않습니다(units: TranscriptUnitDao, empty: str) -> None:
    """빈 전사에도 커터를 불러야 옛 조각이 지워집니다."""
    await units.save_batch(_unit(from_sequence=1, to_sequence=2))

    assert await _covered(empty, ()) is False


async def test_CHUNK_행만_있으면_커터가_돌아야_합니다(empty: str) -> None:
    """**스킵 오판이 검색 구멍입니다.** 커터가 만든 행을 실시간 단위로 세면 안 됩니다."""
    database = database_for(empty)
    index = TranscriptIndexDao(database, _FixedEmbeddings())
    await index.replace_all(str(NOTE), (_chunk("조각"),))
    database.engine.dispose()

    assert await _covered(empty) is False


async def test_커터가_전량을_다시_쓸_때_실시간_단위를_지웁니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    """**안 지우면 같은 말이 두 벌 검색됩니다.**

    커터가 도는 것은 커버리지가 거짓일 때뿐이고, 그때 CHUNK 가 전사를 전량 덮습니다.
    회의가 끝난 시점이라 BATCH 행을 읽을 실시간 소비자도 없습니다.
    """
    await units.save_batch(_unit())
    database = database_for(empty)
    index = TranscriptIndexDao(database, _FixedEmbeddings())

    await index.replace_all(str(NOTE), (_chunk("새 조각"),))
    database.engine.dispose()

    sync = create_engine(empty)
    with sync.connect() as conn:
        kinds = (
            conn.execute(text("SELECT kind FROM transcript_units ORDER BY kind")).scalars().all()
        )
    sync.dispose()

    assert kinds == ["CHUNK"]


async def test_임베딩이_덜_끝난_회의는_커터가_돕니다(units: TranscriptUnitDao, empty: str) -> None:
    """**BATCH 행은 임베딩 없이 먼저 섭니다.**

    마지막 apply 직후가 그 상태인데, 그때 커터를 건너뛰면 벡터 lane 이 `embedding IS NOT
    NULL` 로 거르므로 그 회의가 의미 검색에서 통째로 빕니다.
    """
    await units.save_batch(_unit())

    assert await _covered(empty) is False


async def test_임베딩이_다_채워지면_커터를_건너뜁니다(units: TranscriptUnitDao, empty: str) -> None:
    await units.save_batch(_unit())
    _fill_embeddings(empty)

    assert await _covered(empty) is True


async def test_전사가_줄면_남은_배치가_덮은_것으로_안_봅니다(
    units: TranscriptUnitDao, empty: str
) -> None:
    """**포함 관계로는 상위집합을 못 잡습니다.**

    재분석으로 전사가 짧아지면 옛 배치가 지금 없는 segment 까지 덮고 있습니다. 그것을
    "다 덮었다" 로 읽으면 커터가 안 돌아 사라진 발화가 색인에 남습니다.
    """
    await units.save_batch(_unit(from_sequence=1, to_sequence=2))
    await units.save_batch(_unit("사라진 구간", from_sequence=3, to_sequence=5, segment=TAIL))
    _fill_embeddings(empty)

    assert await _covered(empty, (str(SEGMENT),)) is False


async def test_남긴_줄을_구간_안에서_sequence_순으로_읽고_없는_줄은_뺍니다(
    units: TranscriptUnitDao,
) -> None:
    await units.save_batch(_unit("셋째", from_sequence=3, to_sequence=3, segment=TAIL))
    await units.save_batch(_unit("첫째", from_sequence=1, to_sequence=1))

    lines = await units.find_lines(NOTE, 1, 4)

    assert [(line.sequence, line.text) for line in lines] == [(1, "첫째"), (3, "셋째")]
