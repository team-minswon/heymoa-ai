"""회의 삭제와 프로젝트 색인 갱신의 순서 경계를 실제 PostgreSQL에서 검증합니다."""

from collections.abc import Iterator
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text

from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.search import ProjectKnowledgeDao
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for

PROJECT = parse_tsid("0K9GVJT2C4Q3A")
OTHER_PROJECT = parse_tsid("0K9GVJT2C4Q3B")
NOTE = parse_tsid("0K9GVJT2C4Q2A")
ITEM = parse_tsid("0K9GVJT2C4Q3C")
DELETED_AT = datetime(2026, 10, 19, tzinfo=UTC)


def _deletion(version: int | None = 5) -> NoteDeletionDto:
    return NoteDeletionDto(NOTE, DELETED_AT, (), None if version is None else PROJECT, version)


def _item(content: str = "살아 있는 결정") -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(ITEM, 1), ProposalKind.DECISION, content, True, None, None, None, ()
    )


def _clear(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("TRUNCATE project_knowledge_index, project_knowledge_versions, deleted_notes")
            )
    finally:
        engine.dispose()


@pytest.fixture
def stores(schema: str) -> Iterator[tuple[DeletedNoteDao, ProjectKnowledgeDao]]:
    _clear(schema)
    database = database_for(schema)
    yield DeletedNoteDao(database), ProjectKnowledgeDao(database, FakeEmbeddings(), 64)
    database.engine.dispose()
    _clear(schema)


async def _seed(store: ProjectKnowledgeDao, project: Tsid = PROJECT, version: int = 3) -> None:
    await store.apply_changes(project, version, (_item(),), ())
    await store.advance_version(project, version)


def _version(url: str) -> tuple[int | None, int]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT approval_version, replacing_version FROM project_knowledge_versions"
                    " WHERE project_id = :project"
                ),
                {"project": str(PROJECT)},
            ).one()
            return row[0], row[1]
    finally:
        engine.dispose()


async def test_천_개_항목을_일초_안에_비우고_다른_프로젝트는_보존합니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
) -> None:
    notes, index = stores
    await _seed(index)
    await _seed(index, OTHER_PROJECT)
    engine = create_engine(schema)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO project_knowledge_index"
                    " (project_id, item_id, revision, kind, content, evidence)"
                    " SELECT :project, lpad(n::text, 13, '0'), 1, 'DECISION', '삭제된 근거', '{}'"
                    " FROM generate_series(1, 999) AS n"
                ),
                {"project": str(PROJECT)},
            )
    finally:
        engine.dispose()

    started = perf_counter()
    rows = await notes.delete_by_note(_deletion())
    elapsed = perf_counter() - started
    print(f"프로젝트 항목 1000개 삭제: {elapsed:.4f}s")

    assert (
        rows,
        await index.find_scores(PROJECT, ("결정",)),
        _version(schema),
        await index.find_all_by_references(OTHER_PROJECT, (_item().reference,)),
        await index.find_version(OTHER_PROJECT),
        elapsed < 1,
    ) == (1000, ((),), (None, 5), (_item(),), 3, True)


async def test_옛_삭제_봉투는_프로젝트_색인을_비우지_않습니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
) -> None:
    notes, index = stores
    await _seed(index)
    await notes.delete_by_note(_deletion(None))

    assert await index.find_all_by_references(PROJECT, (_item().reference,)) == (_item(),)


@pytest.mark.parametrize("had_index", [False, True])
async def test_삭제_판을_세워_색인_유무와_관계없이_늦은_옛_항목을_거절합니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
    had_index: bool,
) -> None:
    notes, index = stores
    if had_index:
        await _seed(index)
    await notes.delete_by_note(_deletion())
    accepted = await index.apply_changes(PROJECT, 4, (_item("삭제된 결정"),), ())
    await index.advance_version(PROJECT, 4)

    assert (accepted, _version(schema), await index.find_scores(PROJECT, ("결정",))) == (
        False,
        (None, 5),
        ((),),
    )


@pytest.mark.parametrize("replayed_version", [4, 5])
async def test_중복이나_늦은_삭제는_다시_만든_새_색인을_지우지_않습니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
    replayed_version: int,
) -> None:
    notes, index = stores
    await _seed(index)
    await notes.delete_by_note(_deletion())
    await index.apply_changes(PROJECT, 5, (_item(),), ())
    await index.advance_version(PROJECT, 5)
    rows = await notes.delete_by_note(_deletion(replayed_version))

    assert (
        rows,
        _version(schema),
        await index.find_all_by_references(PROJECT, (_item().reference,)),
    ) == (
        0,
        (5, 5),
        (_item(),),
    )


@pytest.mark.parametrize("writing_version", [5, 6])
async def test_삭제와_같거나_새_판을_이미_읽은_갱신의_페이지는_보존합니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
    writing_version: int,
) -> None:
    notes, index = stores
    await index.apply_changes(PROJECT, writing_version, (_item(),), ())
    await notes.delete_by_note(_deletion())
    await index.advance_version(PROJECT, writing_version)

    assert (
        _version(schema),
        await index.find_all_by_references(PROJECT, (_item().reference,)),
    ) == (
        (writing_version, writing_version),
        (_item(),),
    )


async def test_삭제_뒤_새_판으로_재구축한_결과를_옛_완료가_덮지_않습니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
) -> None:
    notes, index = stores
    await _seed(index)
    await notes.delete_by_note(_deletion())
    accepted = await index.apply_changes(PROJECT, 6, (_item("새 근거의 결정"),), ())
    await index.advance_version(PROJECT, 6)
    await index.advance_version(PROJECT, 3)

    assert (
        accepted,
        _version(schema),
        await index.find_all_by_references(PROJECT, (_item().reference,)),
    ) == (
        True,
        (6, 6),
        (_item("새 근거의 결정"),),
    )


async def test_회의_행_삭제가_실패하면_프로젝트_무효화와_삭제_표식도_롤백합니다(
    stores: tuple[DeletedNoteDao, ProjectKnowledgeDao],
    schema: str,
) -> None:
    notes, index = stores
    await _seed(index)

    def fail_note_delete(*args: Any) -> None:
        if args[2].startswith("DELETE FROM live_context_attempts"):
            raise RuntimeError("회의 삭제 실패")

    engine = notes.database.engine
    event.listen(engine, "before_cursor_execute", fail_note_delete)
    try:
        with pytest.raises(RuntimeError, match="회의 삭제 실패"):
            await notes.delete_by_note(_deletion())
    finally:
        event.remove(engine, "before_cursor_execute", fail_note_delete)

    assert (
        _version(schema),
        await index.find_all_by_references(PROJECT, (_item().reference,)),
        await notes.delete_if_marked(NOTE),
    ) == ((3, 3), (_item(),), False)
