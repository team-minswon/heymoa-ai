"""프로젝트 지식 색인 — 실제 Postgres + pgvector.

임베딩 모델은 가짜입니다. 실제 호출은 과금됩니다.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.assignee import PersonAssignee, SpeakerLabelAssignee
from heymoa.application.dto.meeting_analysis.input import (
    MeetingProposal,
    ParticipantKind,
    ProposalReference,
)
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge_index import (
    AxisFloor,
    EligibleAxes,
    KnowledgeAxes,
)
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgProjectKnowledgeIndex
from tests.factories.policies import BUDGET, POOL

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
FIRST = parse_tsid("0K9GVJT2C4Q3B")
SECOND = parse_tsid("0K9GVJT2C4Q3C")
THIRD = parse_tsid("0K9GVJT2C4Q3D")


class _Embeddings:
    model = "fixed-embedding"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.short = False
        """참이면 마지막 본문의 벡터를 빼고 답합니다. 제공자가 일부만 돌려준 사례입니다."""
        self.meanwhile: Callable[[], Awaitable[None]] | None = None
        """첫 호출이 답하기 전에 한 번 돕니다. 임베딩하는 사이 다른 교체가 본문을 바꾼 사례입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        if self.meanwhile is not None:
            meanwhile, self.meanwhile = self.meanwhile, None
            await meanwhile()
        return [[0.1] * 1536 for _ in (texts[:-1] if self.short else texts)]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


def _item(item_id: Tsid, revision: int, content: str) -> ApprovedItem:
    return ApprovedItem(
        ApprovedReference(item_id, revision),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def _proposal(proposal_id: Tsid, content: str, revision: int = 1) -> MeetingProposal:
    return MeetingProposal(
        ProposalReference(proposal_id, revision),
        ProposalKind.DECISION,
        content,
        ProposalStatus.OPEN,
        None,
        (),
    )


def _proposals(*contents: str) -> tuple[MeetingProposal, ...]:
    return tuple(_proposal(Tsid(900 + offset), content) for offset, content in enumerate(contents))


@pytest.fixture
async def index(schema: str) -> AsyncIterator[tuple[PgProjectKnowledgeIndex, _Embeddings]]:
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
    sync.dispose()
    engine = create_async_engine(schema, POOL, BUDGET)
    embeddings = _Embeddings()
    yield PgProjectKnowledgeIndex(create_session_factory(engine), embeddings, 64), embeddings
    await engine.dispose()


async def test_교체한_승인_버전을_기록하고_모든_항목의_임베딩을_채웁니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    await store.replace_items(
        PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
    )
    measured = await store.measure_axes(PROJECT, ("배포",))
    assert (
        await store.load_version(PROJECT),
        embeddings.texts[:2],
        [axes.semantic is not None for axes in measured[0]],
    ) == (3, ["금요일에 배포한다", "배포 담당은 민수"], [True, True])


async def test_사라진_항목은_지우고_revision이_바뀐_항목만_다시_임베딩합니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    await store.replace_items(
        PROJECT,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 2, "배포 담당은 민수"),
            _item(THIRD, 1, "회고는 격주로 한다"),
        ),
    )
    embeddings.texts.clear()
    await store.replace_items(
        PROJECT, 4, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 3, "배포 담당은 영희"))
    )
    replaced = list(embeddings.texts)
    measured = await store.measure_axes(PROJECT, ("배포",))
    assert (replaced, [axes.reference for axes in measured[0]]) == (
        ["배포 담당은 영희"],
        [ApprovedReference(FIRST, 1), ApprovedReference(SECOND, 3)],
    )


async def test_제공자가_벡터를_덜_주면_실패하고_승인_버전을_기록하지_않습니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.replace_items(
            PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
        )
    assert await store.load_version(PROJECT) is None


async def test_벡터_수가_본문_수와_다르면_어느_본문의_임베딩도_적지_않습니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    """앞에서부터 짝지어 적으면 빠진 벡터가 어느 본문 것이었는지와 무관하게 벡터가 엇갈려 붙습니다."""
    store, embeddings = index
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.replace_items(
            PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
        )
    embeddings.short = False
    measured = await store.measure_axes(PROJECT, ("배포",))
    assert [axes.semantic for axes in measured[0]] == [None, None]


async def test_덜_채운_승인_버전을_같은_버전으로_다시_교체하면_기록합니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    items = (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.replace_items(PROJECT, 3, items)
    embeddings.short = False
    await store.replace_items(PROJECT, 3, items)
    assert await store.load_version(PROJECT) == 3


async def test_더_새_승인_버전으로_바뀐_색인은_늦게_온_옛_교체가_되돌리지_않습니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, _ = index
    newer = _item(FIRST, 1, "금요일에 배포한다")
    await store.replace_items(PROJECT, 4, (newer,))
    await store.replace_items(PROJECT, 3, ())
    assert (
        await store.load_version(PROJECT),
        await store.load_items(PROJECT, (newer.reference,)),
    ) == (4, (newer,))


async def test_임베딩하는_사이_본문이_바뀐_항목은_옛_벡터를_물지_않고_새_본문으로_다시_삽니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings], schema: str
) -> None:
    store, embeddings = index

    async def change_content() -> None:
        sync = create_engine(schema)
        with sync.begin() as conn:
            conn.execute(
                text(
                    "UPDATE project_knowledge_index SET content = '토요일에 배포한다', revision = 2 "
                    "WHERE item_id = :item_id"
                ),
                {"item_id": str(FIRST)},
            )
        sync.dispose()

    embeddings.meanwhile = change_content
    await store.replace_items(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    assert embeddings.texts == ["금요일에 배포한다", "토요일에 배포한다"]


async def test_항목이_모두_사라진_승인_버전은_색인을_비우고_버전을_기록합니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, _ = index
    await store.replace_items(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    await store.replace_items(PROJECT, 4, ())
    assert (
        await store.load_items(PROJECT, (ApprovedReference(FIRST, 1),)),
        await store.load_version(PROJECT),
    ) == ((), 4)


async def test_항목이_없는_프로젝트는_질의를_임베딩하지_않습니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    assert (await store.measure_axes(PROJECT, ("배포",)), embeddings.texts) == (((),), [])


async def test_항목이_없는_프로젝트는_문턱_측정에서도_질의를_임베딩하지_않고_잰_쌍이_0입니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index
    measured = await store.measure_eligible(PROJECT, _proposals("배포"), AxisFloor(0.0, 0.0))
    assert (measured, embeddings.texts) == (EligibleAxes(((),), 0), [])


async def test_제공자가_질의_벡터를_덜_주면_의미_축을_비우지_않고_실패합니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    """질의와 벡터 배열의 길이가 다르면 SQL 이 모자란 쪽을 NULL 로 채워 의미 축이 조용히 사라집니다."""
    store, embeddings = index
    await store.replace_items(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.measure_eligible(PROJECT, _proposals("배포", "회고"), AxisFloor(0.0, 0.0))


async def test_읽은_항목은_할_일_상태와_근거를_그대로_돌려주고_없는_참조는_뺍니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, _ = index
    task = ApprovedItem(
        ApprovedReference(THIRD, 2),
        ProposalKind.ACTION_ITEM,
        "배포 스크립트 정리",
        True,
        TaskStatus.OPEN,
        PersonAssignee(ParticipantKind.USER, SECOND, "민수"),
        date(2026, 9, 18),
        (FIRST,),
    )
    await store.replace_items(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), task))
    loaded = await store.load_items(
        PROJECT, (ApprovedReference(THIRD, 2), ApprovedReference(FIRST, 9))
    )
    assert loaded == (task,)


async def test_교체가_끝나기_전에_다른_교체가_행을_바꾸면_앞_교체는_승인_버전을_기록하지_않습니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, embeddings = index

    async def replace_newer() -> None:
        await store.replace_items(PROJECT, 4, (_item(SECOND, 1, "배포 담당은 민수"),))

    embeddings.meanwhile = replace_newer
    await store.replace_items(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    assert await store.load_version(PROJECT) == 4


async def test_회의_라벨_담당도_그대로_돌려줍니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, _ = index
    task = ApprovedItem(
        ApprovedReference(THIRD, 1),
        ProposalKind.ACTION_ITEM,
        "회고 정리",
        True,
        TaskStatus.OPEN,
        SpeakerLabelAssignee(FIRST, "S1"),
        None,
        (),
    )
    await store.replace_items(PROJECT, 3, (task,))
    assert await store.load_items(PROJECT, (task.reference,)) == (task,)


async def test_담당과_기한만_바뀐_할_일을_교체하면_새_담당과_기한을_돌려줍니다(
    index: tuple[PgProjectKnowledgeIndex, _Embeddings],
) -> None:
    store, _ = index
    before = ApprovedItem(
        ApprovedReference(THIRD, 1),
        ProposalKind.ACTION_ITEM,
        "회고 정리",
        True,
        TaskStatus.OPEN,
        PersonAssignee(ParticipantKind.GUEST, SECOND, "민수"),
        date(2026, 9, 18),
        (),
    )
    after = replace(before, assignee=SpeakerLabelAssignee(FIRST, "S2"), due=date(2026, 9, 25))
    await store.replace_items(PROJECT, 3, (before,))
    await store.replace_items(PROJECT, 4, (after,))
    assert await store.load_items(PROJECT, (after.reference,)) == (after,)


def _unit(*weights: tuple[int, float]) -> list[float]:
    vector = [0.0] * 1536
    for position, weight in weights:
        vector[position] = weight
    norm = sum(value * value for value in vector) ** 0.5
    return [value / norm for value in vector]


_VECTORS = {
    "금요일에 배포한다": _unit((0, 1.0)),
    "배포 담당은 민수": _unit((1, 1.0)),
    "회고는 격주로 한다": _unit((2, 1.0)),
    "배포 일정": _unit((0, 0.8), (1, 0.6)),
}
"""질의 `배포 일정` 은 첫 항목과 코사인 0.8, 둘째와 0.6, 셋째와 0 입니다."""


class _Vectors(_Embeddings):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [_VECTORS[text] for text in texts]


@pytest.fixture
async def scored(schema: str) -> AsyncIterator[PgProjectKnowledgeIndex]:
    """항목 셋을 넣고 셋째의 임베딩을 비웁니다. 의미 축이 없는 항목은 표면 축으로만 넘어야 합니다."""
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
    engine = create_async_engine(schema, POOL, BUDGET)
    store = PgProjectKnowledgeIndex(create_session_factory(engine), _Vectors(), 64)
    await store.replace_items(
        PROJECT,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 1, "배포 담당은 민수"),
            _item(THIRD, 1, "회고는 격주로 한다"),
        ),
    )
    with sync.begin() as conn:
        conn.execute(
            text("UPDATE project_knowledge_index SET embedding = NULL WHERE item_id = :item_id"),
            {"item_id": str(THIRD)},
        )
    sync.dispose()
    yield store
    await engine.dispose()


async def test_질의_벡터를_한_번만_바꿔도_축_값은_쌍마다_잰_값과_같습니다(
    scored: PgProjectKnowledgeIndex, schema: str
) -> None:
    sync = create_engine(schema)
    with sync.connect() as conn:
        expected_surface = [
            conn.execute(text("SELECT similarity(:a, '배포 일정')"), {"a": content}).scalar_one()
            for content in ("금요일에 배포한다", "배포 담당은 민수", "회고는 격주로 한다")
        ]
    sync.dispose()
    (axes,) = await scored.measure_axes(PROJECT, ("배포 일정",))
    assert (
        [item.surface for item in axes],
        [None if item.semantic is None else round(item.semantic, 6) for item in axes],
    ) == (expected_surface, [0.8, 0.6, None])


async def test_문턱을_넘은_축만_돌려주는_결과는_전체를_재고_거른_결과와_같습니다(
    scored: PgProjectKnowledgeIndex,
) -> None:
    """임베딩 없는 항목과 의미 점수로만 넘는 항목이 Python 규칙과 같은 쪽으로 갈리는지 봅니다."""
    (every,) = await scored.measure_axes(PROJECT, ("배포 일정",))
    floor = AxisFloor(surface=every[1].surface, semantic=0.7)

    def passes(item: KnowledgeAxes) -> bool:
        return item.surface >= floor.surface or (
            item.semantic is not None and item.semantic >= floor.semantic
        )

    eligible = await scored.measure_eligible(PROJECT, _proposals("배포 일정"), floor)
    assert (eligible.per_query, eligible.pairs) == ((tuple(filter(passes, every)),), 3)


async def test_표면_점수가_문턱과_정확히_같은_항목은_넘은_것으로_봅니다(
    scored: PgProjectKnowledgeIndex, schema: str
) -> None:
    """읽어 온 축 값은 반올림된 문자열이라 문턱으로 되넘기면 경계보다 조금 아래가 됩니다. 원래 값을 따로 읽습니다."""
    sync = create_engine(schema)
    with sync.connect() as conn:
        exact = conn.execute(
            text("SELECT CAST(similarity('배포 담당은 민수', '배포 일정') AS double precision)")
        ).scalar_one()
    sync.dispose()
    eligible = await scored.measure_eligible(
        PROJECT, _proposals("배포 일정"), AxisFloor(surface=exact, semantic=1.0)
    )
    assert [item.reference.id for item in eligible.per_query[0]] == [SECOND]


async def test_영벡터라_의미_점수가_NaN인_항목은_의미_문턱을_넘은_것으로_보지_않습니다(
    scored: PgProjectKnowledgeIndex, schema: str
) -> None:
    """Postgres 는 `NaN` 을 어느 수보다 크게 비교합니다. 그대로 두면 모든 항목이 의미 문턱을 넘습니다."""
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(
            text(
                "UPDATE project_knowledge_index SET embedding = CAST(:zero AS vector) "
                "WHERE item_id = :item_id"
            ),
            {"zero": str([0.0] * 1536), "item_id": str(SECOND)},
        )
    sync.dispose()
    floor = AxisFloor(surface=1.0, semantic=0.7)
    eligible = await scored.measure_eligible(PROJECT, _proposals("배포 일정"), floor)
    assert [item.reference for item in eligible.per_query[0]] == [ApprovedReference(FIRST, 1)]


async def test_실시간_분류가_같은_명제로_산_임베딩은_다시_사지_않고_축_값은_새로_산_것과_같습니다(
    schema: str,
) -> None:
    """id·revision·문장·모델이 모두 같은 저장본만 씁니다. 하나라도 다르면 새로 삽니다."""
    engine = create_async_engine(schema, POOL, BUDGET)
    vectors = _Vectors()
    store = PgProjectKnowledgeIndex(create_session_factory(engine), vectors, 64)
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
        conn.execute(text("DELETE FROM candidate_index"))
        conn.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                "embedding, embedding_model, revision, kind, status) VALUES "
                "(:id, '0K9GVJT2C4Q30', 1, :content, CAST(:vector AS vector), :model, :revision, "
                "'DECISION', 'OPEN')"
            ),
            [
                {
                    "id": str(Tsid(candidate)),
                    "content": content,
                    "vector": str(_VECTORS["배포 일정"]),
                    "model": model,
                    "revision": 1,
                }
                for candidate, content, model in (
                    (901, "배포 일정", vectors.model),
                    (902, "배포 일정", vectors.model),
                    (903, "옛 문장", vectors.model),
                    (904, "배포 일정", "다른 모델"),
                )
            ],
        )
    sync.dispose()
    await store.replace_items(
        PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "배포 담당은 민수"))
    )
    vectors.texts.clear()
    proposals = (
        _proposal(Tsid(901), "배포 일정"),
        _proposal(Tsid(902), "배포 일정", revision=2),
        _proposal(Tsid(903), "배포 일정"),
        _proposal(Tsid(904), "배포 일정"),
        _proposal(Tsid(905), "배포 일정"),
    )
    floor = AxisFloor(0.0, 0.0)
    reused = await store.measure_eligible(PROJECT, proposals, floor)
    bought = vectors.texts.copy()
    fresh = await store.measure_eligible(PROJECT, (_proposal(Tsid(906), "배포 일정"),), floor)
    await engine.dispose()
    assert (len(bought), set(reused.per_query)) == (4, set(fresh.per_query))


async def test_저장본과_새로_산_임베딩이_섞여도_축은_자기_명제의_것입니다(schema: str) -> None:
    """저장본을 앞에 몰고 새로 산 것을 뒤에 붙이면 둘째 명제가 셋째 명제의 벡터로 잽니다."""
    engine = create_async_engine(schema, POOL, BUDGET)
    vectors = _Vectors()
    store = PgProjectKnowledgeIndex(create_session_factory(engine), vectors, 64)
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
        conn.execute(text("DELETE FROM candidate_index"))
        conn.execute(
            text(
                "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content, "
                "embedding, embedding_model, revision, kind, status) VALUES "
                "(:id, '0K9GVJT2C4Q30', 1, :content, CAST(:vector AS vector), :model, 1, "
                "'DECISION', 'OPEN')"
            ),
            [
                {
                    "id": str(Tsid(candidate)),
                    "content": content,
                    "vector": str(_VECTORS[content]),
                    "model": vectors.model,
                }
                for candidate, content in ((911, "회고는 격주로 한다"), (913, "배포 담당은 민수"))
            ],
        )
    sync.dispose()
    await store.replace_items(
        PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "배포 담당은 민수"))
    )
    contents = ("회고는 격주로 한다", "배포 일정", "배포 담당은 민수")
    floor = AxisFloor(0.0, 0.0)
    mixed = await store.measure_eligible(
        PROJECT,
        tuple(_proposal(Tsid(911 + offset), c) for offset, c in enumerate(contents)),
        floor,
    )
    fresh = await store.measure_eligible(
        PROJECT,
        tuple(_proposal(Tsid(921 + offset), c) for offset, c in enumerate(contents)),
        floor,
    )
    await engine.dispose()
    assert mixed.per_query == fresh.per_query
