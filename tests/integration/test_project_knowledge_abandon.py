"""임베딩 제공자가 한 항목을 거절해도 승인 지식 색인이 판을 올리는가를 실제 PostgreSQL 에서 봅니다."""

from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.persistence.search import ProjectKnowledgeDao
from heymoa.infrastructure.persistence.search.embedding_rejection import ABANDONED_MODEL
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
GOOD = parse_tsid("0K9GVJT2C4Q3C")
BAD = parse_tsid("0K9GVJT2C4Q3D")
REJECTED = "제공자가 거절하는 본문"


class _RejectingEmbeddings(FakeEmbeddings):
    """`REJECTED` 가 든 요청을 400 으로 거절합니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        if REJECTED in texts:
            self.batches.append(list(texts))
            request = httpx.Request("POST", "https://gateway/embeddings")
            raise httpx.HTTPStatusError(
                "bad input", request=request, response=httpx.Response(400, request=request)
            )
        return await super().aembed_documents(texts)


def _item(item_id: object, content: str, revision: int = 1) -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(item_id, revision),  # type: ignore[arg-type]
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def _rows(url: str) -> dict[str, tuple[bool, str | None]]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT item_id, embedding IS NOT NULL, embedding_model"
                    " FROM project_knowledge_index WHERE project_id = :project"
                ),
                {"project": str(PROJECT)},
            ).all()
            return {row[0]: (row[1], row[2]) for row in rows}
    finally:
        engine.dispose()


@pytest.fixture
def store(schema: str) -> Iterator[tuple[ProjectKnowledgeDao, _RejectingEmbeddings]]:
    engine = create_engine(schema)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
    engine.dispose()
    database = database_for(schema)
    embeddings = _RejectingEmbeddings()
    yield ProjectKnowledgeDao(database, embeddings, 64), embeddings
    database.engine.dispose()


async def test_거절된_항목만_포기로_남기고_적용은_성공합니다(
    store: tuple[ProjectKnowledgeDao, _RejectingEmbeddings], schema: str
) -> None:
    index, _ = store

    applied = await index.apply_changes(
        PROJECT, 3, (_item(GOOD, "살아 있는 결정"), _item(BAD, REJECTED)), ()
    )

    assert (applied, _rows(schema)) == (
        True,
        {str(GOOD): (True, "fake-embedding"), str(BAD): (False, ABANDONED_MODEL)},
    )


async def test_포기한_항목은_다음_적용에서_다시_묻지_않습니다(
    store: tuple[ProjectKnowledgeDao, _RejectingEmbeddings],
) -> None:
    index, embeddings = store
    await index.apply_changes(PROJECT, 3, (_item(GOOD, "살아 있는 결정"), _item(BAD, REJECTED)), ())
    embeddings.batches.clear()

    await index.apply_changes(PROJECT, 4, (), ())

    assert embeddings.batches == []


async def test_본문이_바뀐_새_판은_다시_임베딩합니다(
    store: tuple[ProjectKnowledgeDao, _RejectingEmbeddings], schema: str
) -> None:
    index, _ = store
    await index.apply_changes(PROJECT, 3, (_item(BAD, REJECTED),), ())

    await index.apply_changes(PROJECT, 4, (_item(BAD, "고친 결정", revision=2),), ())

    assert _rows(schema)[str(BAD)] == (True, "fake-embedding")
