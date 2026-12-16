"""프로젝트 지식 색인 — 실제 Postgres + pgvector.

임베딩 모델은 가짜입니다. 실제 호출은 과금됩니다.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.assignee import PersonAssigneeDto, SpeakerLabelAssigneeDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingProposalDto,
    ParticipantKind,
    ProposalReferenceDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ScoreFloorDto,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.persistence.search import ProjectKnowledgeDao
from tests.doubles.database import database_for

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
FIRST = parse_tsid("0K9GVJT2C4Q3B")
SECOND = parse_tsid("0K9GVJT2C4Q3C")
THIRD = parse_tsid("0K9GVJT2C4Q3D")
READER = KnowledgeReaderDto(parse_tsid("0K9GVJT2C4Q3E"), parse_tsid("0K9GVJT2C4Q3F"))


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


def _item(item_id: Tsid, revision: int, content: str) -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(item_id, revision),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def _proposal(proposal_id: Tsid, content: str, revision: int = 1) -> MeetingProposalDto:
    return MeetingProposalDto(
        ProposalReferenceDto(proposal_id, revision),
        ProposalKind.DECISION,
        content,
        ProposalStatus.OPEN,
        None,
        (),
    )


def _proposals(*contents: str) -> tuple[MeetingProposalDto, ...]:
    return tuple(_proposal(Tsid(900 + offset), content) for offset, content in enumerate(contents))


@pytest.fixture
async def index(schema: str) -> AsyncIterator[tuple[ProjectKnowledgeDao, _Embeddings]]:
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
    sync.dispose()
    database = database_for(schema)
    embeddings = _Embeddings()
    yield ProjectKnowledgeDao(database, embeddings, 64), embeddings
    database.engine.dispose()


async def _catch_up(
    store: ProjectKnowledgeDao,
    version: int,
    items: tuple[ApprovedItemDto, ...],
    ended: tuple[Tsid, ...] = (),
) -> None:
    """서버 변경분 한 쪽을 쓰고 그 판까지 따라잡았다고 적습니다."""
    await store.apply_changes(PROJECT, version, items, ended)
    await store.advance_version(PROJECT, version)


async def test_따라잡은_승인_버전을_기록하고_바뀐_항목의_임베딩을_채웁니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    await _catch_up(
        store, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
    )
    measured = await store.find_scores(PROJECT, ("배포",))
    assert (
        await store.find_version(PROJECT),
        embeddings.texts[:2],
        [axes.semantic is not None for axes in measured[0]],
    ) == (3, ["금요일에 배포한다", "배포 담당은 민수"], [True, True])


async def test_끝난_항목은_지우고_revision이_바뀐_항목만_다시_임베딩합니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    await _catch_up(
        store,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 2, "배포 담당은 민수"),
            _item(THIRD, 1, "회고는 격주로 한다"),
        ),
    )
    embeddings.texts.clear()
    await _catch_up(store, 4, (_item(SECOND, 3, "배포 담당은 영희"),), (THIRD,))
    replaced = list(embeddings.texts)
    measured = await store.find_scores(PROJECT, ("배포",))
    assert (replaced, [axes.reference for axes in measured[0]]) == (
        ["배포 담당은 영희"],
        [ApprovedReferenceDto(FIRST, 1), ApprovedReferenceDto(SECOND, 3)],
    )


async def test_벡터_수가_본문_수와_다르면_어느_본문의_임베딩도_적지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    """앞에서부터 짝지어 적으면 빠진 벡터가 어느 본문 것이었는지와 무관하게 벡터가 엇갈려 붙습니다."""
    store, embeddings = index
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.apply_changes(
            PROJECT,
            3,
            (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수")),
            (),
        )
    embeddings.short = False
    measured = await store.find_scores(PROJECT, ("배포",))
    assert [axes.semantic for axes in measured[0]] == [None, None]


async def test_덜_채운_변경분을_다시_쓰면_빈_임베딩을_채웁니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    items = (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 2, "배포 담당은 민수"))
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.apply_changes(PROJECT, 3, items, ())
    embeddings.short = False
    await store.apply_changes(PROJECT, 3, items, ())
    measured = await store.find_scores(PROJECT, ("배포",))
    assert [axes.semantic is not None for axes in measured[0]] == [True, True]


async def test_같은_변경분을_두_번_써도_결과가_같고_임베딩을_다시_사지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    first = _item(FIRST, 1, "금요일에 배포한다")
    await _catch_up(store, 3, (first,))
    await _catch_up(store, 3, (first,))
    assert (
        await store.find_all_by_references(PROJECT, (first.reference,)),
        await store.find_version(PROJECT),
        embeddings.texts,
    ) == ((first,), 3, ["금요일에 배포한다"])


async def test_늦게_끝난_옛_따라잡기는_승인_버전을_되돌리지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    await store.advance_version(PROJECT, 4)
    await store.advance_version(PROJECT, 3)
    assert await store.find_version(PROJECT) == 4


async def test_늦게_온_옛_revision은_새_revision을_덮지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    newer = _item(FIRST, 2, "토요일에 배포한다")
    await store.apply_changes(PROJECT, 3, (newer,), ())
    await store.apply_changes(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),), ())
    assert await store.find_all_by_references(PROJECT, (newer.reference,)) == (newer,)


async def test_임베딩하는_사이_본문이_바뀐_항목은_옛_벡터를_물지_않고_새_본문으로_다시_삽니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings], schema: str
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
    await store.apply_changes(PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"),), ())
    assert embeddings.texts == ["금요일에 배포한다", "토요일에 배포한다"]


async def test_모든_항목이_끝나면_색인을_비우고_버전을_기록합니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    await _catch_up(store, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    await _catch_up(store, 4, (), (FIRST,))
    assert (
        await store.find_all_by_references(PROJECT, (ApprovedReferenceDto(FIRST, 1),)),
        await store.find_version(PROJECT),
    ) == ((), 4)


async def test_항목이_없는_프로젝트는_질의를_임베딩하지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    assert (await store.find_scores(PROJECT, ("배포",)), embeddings.texts) == (((),), [])


async def test_항목이_없는_프로젝트는_문턱_측정에서도_질의를_임베딩하지_않고_잰_쌍이_0입니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    measured = await store.find_eligible_scores(
        PROJECT, _proposals("배포"), ScoreFloorDto(0.0, 0.0)
    )
    assert (measured, embeddings.texts) == (EligibleScoresDto(((),), 0), [])


async def test_제공자가_질의_벡터를_덜_주면_의미_축을_비우지_않고_실패합니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    """질의와 벡터 배열의 길이가 다르면 SQL 이 모자란 쪽을 NULL 로 채워 의미 축이 조용히 사라집니다."""
    store, embeddings = index
    await _catch_up(store, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    embeddings.short = True
    with pytest.raises(ValueError):
        await store.find_eligible_scores(
            PROJECT, _proposals("배포", "회고"), ScoreFloorDto(0.0, 0.0)
        )


async def test_읽은_항목은_할_일_상태와_근거를_그대로_돌려주고_없는_참조는_뺍니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    task = ApprovedItemDto(
        ApprovedReferenceDto(THIRD, 2),
        ProposalKind.ACTION_ITEM,
        "배포 스크립트 정리",
        True,
        TaskStatus.OPEN,
        PersonAssigneeDto(ParticipantKind.USER, SECOND, "민수"),
        date(2026, 9, 18),
        (FIRST,),
    )
    await _catch_up(store, 3, (_item(FIRST, 1, "금요일에 배포한다"), task))
    loaded = await store.find_all_by_references(
        PROJECT, (ApprovedReferenceDto(THIRD, 2), ApprovedReferenceDto(FIRST, 9))
    )
    assert loaded == (task,)


async def test_회의_라벨_담당도_그대로_돌려줍니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    task = ApprovedItemDto(
        ApprovedReferenceDto(THIRD, 1),
        ProposalKind.ACTION_ITEM,
        "회고 정리",
        True,
        TaskStatus.OPEN,
        SpeakerLabelAssigneeDto(FIRST, "S1"),
        None,
        (),
    )
    await _catch_up(store, 3, (task,))
    assert await store.find_all_by_references(PROJECT, (task.reference,)) == (task,)


async def test_담당과_기한만_바뀐_할_일을_덮어쓰면_새_담당과_기한을_돌려줍니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, _ = index
    before = ApprovedItemDto(
        ApprovedReferenceDto(THIRD, 1),
        ProposalKind.ACTION_ITEM,
        "회고 정리",
        True,
        TaskStatus.OPEN,
        PersonAssigneeDto(ParticipantKind.GUEST, SECOND, "민수"),
        date(2026, 9, 18),
        (),
    )
    after = replace(before, assignee=SpeakerLabelAssigneeDto(FIRST, "S2"), due=date(2026, 9, 25))
    await _catch_up(store, 3, (before,))
    await _catch_up(store, 4, (after,))
    assert await store.find_all_by_references(PROJECT, (after.reference,)) == (after,)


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
async def scored(schema: str) -> AsyncIterator[ProjectKnowledgeDao]:
    """항목 셋을 넣고 셋째의 임베딩을 비웁니다. 의미 축이 없는 항목은 표면 축으로만 넘어야 합니다."""
    sync = create_engine(schema)
    with sync.begin() as conn:
        conn.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
    database = database_for(schema)
    store = ProjectKnowledgeDao(database, _Vectors(), 64)
    await store.apply_changes(
        PROJECT,
        3,
        (
            _item(FIRST, 1, "금요일에 배포한다"),
            _item(SECOND, 1, "배포 담당은 민수"),
            _item(THIRD, 1, "회고는 격주로 한다"),
        ),
        (),
    )
    with sync.begin() as conn:
        conn.execute(
            text("UPDATE project_knowledge_index SET embedding = NULL WHERE item_id = :item_id"),
            {"item_id": str(THIRD)},
        )
    sync.dispose()
    yield store
    database.engine.dispose()


async def test_질의_벡터를_한_번만_바꿔도_축_값은_쌍마다_잰_값과_같습니다(
    scored: ProjectKnowledgeDao, schema: str
) -> None:
    sync = create_engine(schema)
    with sync.connect() as conn:
        expected_surface = [
            conn.execute(text("SELECT similarity(:a, '배포 일정')"), {"a": content}).scalar_one()
            for content in ("금요일에 배포한다", "배포 담당은 민수", "회고는 격주로 한다")
        ]
    sync.dispose()
    (axes,) = await scored.find_scores(PROJECT, ("배포 일정",))
    assert (
        [item.surface for item in axes],
        [None if item.semantic is None else round(item.semantic, 6) for item in axes],
    ) == (expected_surface, [0.8, 0.6, None])


async def test_문턱을_넘은_축만_돌려주는_결과는_전체를_재고_거른_결과와_같습니다(
    scored: ProjectKnowledgeDao,
) -> None:
    """임베딩 없는 항목과 의미 점수로만 넘는 항목이 Python 규칙과 같은 쪽으로 갈리는지 봅니다."""
    (every,) = await scored.find_scores(PROJECT, ("배포 일정",))
    floor = ScoreFloorDto(surface=every[1].surface, semantic=0.7)

    def passes(item: KnowledgeScoreDto) -> bool:
        return item.surface >= floor.surface or (
            item.semantic is not None and item.semantic >= floor.semantic
        )

    eligible = await scored.find_eligible_scores(PROJECT, _proposals("배포 일정"), floor)
    assert (eligible.per_query, eligible.pairs) == ((tuple(filter(passes, every)),), 3)


async def test_표면_점수가_문턱과_정확히_같은_항목은_넘은_것으로_봅니다(
    scored: ProjectKnowledgeDao, schema: str
) -> None:
    """읽어 온 축 값은 반올림된 문자열이라 문턱으로 되넘기면 경계보다 조금 아래가 됩니다. 원래 값을 따로 읽습니다."""
    sync = create_engine(schema)
    with sync.connect() as conn:
        exact = conn.execute(
            text("SELECT CAST(similarity('배포 담당은 민수', '배포 일정') AS double precision)")
        ).scalar_one()
    sync.dispose()
    eligible = await scored.find_eligible_scores(
        PROJECT, _proposals("배포 일정"), ScoreFloorDto(surface=exact, semantic=1.0)
    )
    assert [item.reference.id for item in eligible.per_query[0]] == [SECOND]


async def test_영벡터라_의미_점수가_NaN인_항목은_의미_문턱을_넘은_것으로_보지_않습니다(
    scored: ProjectKnowledgeDao, schema: str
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
    floor = ScoreFloorDto(surface=1.0, semantic=0.7)
    eligible = await scored.find_eligible_scores(PROJECT, _proposals("배포 일정"), floor)
    assert [item.reference for item in eligible.per_query[0]] == [ApprovedReferenceDto(FIRST, 1)]


async def test_실시간_분류가_같은_명제로_산_임베딩만_다시_사지_않습니다(
    schema: str,
) -> None:
    """id·revision·문장·모델이 모두 같은 저장본만 씁니다. 하나라도 다르면 새로 삽니다."""
    database = database_for(schema)
    vectors = _Vectors()
    store = ProjectKnowledgeDao(database, vectors, 64)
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
    await store.apply_changes(
        PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "배포 담당은 민수")), ()
    )
    vectors.texts.clear()
    proposals = (
        _proposal(Tsid(901), "배포 일정"),
        _proposal(Tsid(902), "배포 일정", revision=2),
        _proposal(Tsid(903), "배포 일정"),
        _proposal(Tsid(904), "배포 일정"),
        _proposal(Tsid(905), "배포 일정"),
    )
    floor = ScoreFloorDto(0.0, 0.0)
    await store.find_eligible_scores(PROJECT, proposals, floor)
    database.engine.dispose()
    assert len(vectors.texts) == 4


async def test_저장본과_새로_산_임베딩이_섞여도_축은_자기_명제의_것입니다(schema: str) -> None:
    """저장본을 앞에 몰고 새로 산 것을 뒤에 붙이면 둘째 명제가 셋째 명제의 벡터로 잽니다."""
    database = database_for(schema)
    vectors = _Vectors()
    store = ProjectKnowledgeDao(database, vectors, 64)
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
    await store.apply_changes(
        PROJECT, 3, (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "배포 담당은 민수")), ()
    )
    contents = ("회고는 격주로 한다", "배포 일정", "배포 담당은 민수")
    floor = ScoreFloorDto(0.0, 0.0)
    mixed = await store.find_eligible_scores(
        PROJECT,
        tuple(_proposal(Tsid(911 + offset), c) for offset, c in enumerate(contents)),
        floor,
    )
    fresh = await store.find_eligible_scores(
        PROJECT,
        tuple(_proposal(Tsid(921 + offset), c) for offset, c in enumerate(contents)),
        floor,
    )
    database.engine.dispose()
    assert mixed.per_query == fresh.per_query


class _Approvals:
    """승인 버전마다 그 판에서 바뀐 항목입니다. `since` 뒤의 판을 모아 한 쪽으로 냅니다."""

    def __init__(self, versions: dict[int, tuple[ApprovedItemDto, ...]]) -> None:
        self.versions = versions
        self.reads: list[int] = []

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        self.reads.append(query.since)
        changed = {
            item.reference.id: item
            for version, items in sorted(self.versions.items())
            if version > query.since
            for item in items
        }
        return KnowledgeChangesDto(max(self.versions), tuple(changed.values()), (), None)


async def test_승인_버전이_하나_오른_뒤_따라잡기는_바뀐_항목만_읽고_임베딩합니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    store, embeddings = index
    approvals = _Approvals(
        {3: (_item(FIRST, 1, "금요일에 배포한다"), _item(SECOND, 1, "배포 담당은 민수"))}
    )
    sync = ProjectIndexSyncService(approvals, store, 3)
    await sync.catch_up(READER, PROJECT, 3)
    embeddings.texts.clear()
    approvals.versions[4] = (_item(SECOND, 2, "배포 담당은 영희"),)
    await sync.catch_up(READER, PROJECT, 4)
    assert (approvals.reads, embeddings.texts, await store.find_version(PROJECT)) == (
        [0, 3],
        ["배포 담당은 영희"],
        4,
    )


async def test_늦게_온_옛_판의_쪽은_새_판이_지운_항목을_되살리지_않습니다(
    index: tuple[ProjectKnowledgeDao, _Embeddings],
) -> None:
    """B(판 5)가 끝난 항목을 지운 뒤, 그 전에 읽기 시작한 A(판 4)의 쪽이 늦게 씁니다."""
    store, _ = index
    await _catch_up(store, 3, (_item(FIRST, 1, "금요일에 배포한다"),))
    newer = await store.apply_changes(PROJECT, 5, (), (FIRST,))
    stale = await store.apply_changes(PROJECT, 4, (_item(FIRST, 2, "토요일에 배포한다"),), ())
    assert (
        newer,
        stale,
        await store.find_all_by_references(PROJECT, (ApprovedReferenceDto(FIRST, 2),)),
    ) == (True, False, ())
