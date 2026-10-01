"""`context: auto` 가 범위 크기로 `scoped` 와 `index` 중 하나의 렌더를 고르는지 봅니다."""

from dataclasses import replace
from typing import Any, cast

from heymoa.application.dto.notes import (
    NoteProposals,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
    WorkspaceNotes,
)
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.dto.project_knowledge import KnowledgeEntries, KnowledgeItems
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.policies.chat import ContextKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.runtime import AgentContext
from tests.factories.chat import context, turn
from tests.factories.notes import brief, snapshot, workspace
from tests.factories.policies import RENDERING, TURN, tool_deps

PROJECT = "0HZX2K7M9Q4AE"
SHORT, LONG, OTHER = "0NOTE00000001", "0NOTE00000002", "0NOTE00000003"
HALF = RENDERING.scoped_transcript_chars // 2 + 1


class _Notes(ContextSource):
    """회의록 id 마다 다른 노트를 돌려줍니다."""

    def __init__(self, *found: NoteSnapshot) -> None:
        self._found = {each.note_id: each for each in found}

    async def note(self, note_id: str) -> NoteSnapshot:
        return self._found[note_id]

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        return workspace(*(brief(note_id) for note_id in self._found))

    async def read_proposals(self, note_id: str) -> NoteProposals:
        return NoteProposals(note_id)

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLine, ...]:
        return ()


class _Knowledge:
    def __init__(self, more: bool) -> None:
        self._more = more

    async def read_items(self, reader: object, query: object) -> KnowledgeItems:
        item = ApprovedItem(
            ApprovedReference(Tsid(1), 1),
            ProposalKind.DECISION,
            "가" * (RENDERING.index_item_chars + 20),
            True,
            None,
            None,
            None,
            (),
        )
        return KnowledgeItems(4, KnowledgeEntries((item,), self._more, None))


def _spoken(note_id: str, chars: int) -> NoteSnapshot:
    return replace(snapshot(note_id), lines=(SpokenLine("가" * chars, 0),))


def _context(*found: NoteSnapshot) -> AgentContext:
    ctx = replace(
        context(),
        sources=_Notes(*found),
        turn=turn(note_ids=tuple(each.note_id for each in found), project_ids=(PROJECT,)),
    )
    return replace(
        ctx,
        turn=replace(ctx.turn, workspace_id="0HZX2K7M9Q4AD", requested_by_user_id="0HZX2K7M9Q4AC"),
    )


async def _sections(
    kind: ContextKind, *found: NoteSnapshot, more: bool = False
) -> tuple[dict[str, str], dict[str, Any]]:
    ctx = _context(*found)
    deps = tool_deps(knowledge=cast(Any, _Knowledge(more)))
    sections = dict(await build_retriever(kind, TURN, deps).build_sections(ctx))
    return sections, dict(ctx.references.to_state())


async def test_짧은_범위는_scoped_와_같게_싣는다() -> None:
    found = (snapshot(SHORT),)

    assert (await _sections(ContextKind.AUTO, *found))[0] == (
        await _sections(ContextKind.SCOPED, *found)
    )[0]


async def test_긴_전사가_있으면_범위를_index_처럼_싣는다() -> None:
    found = (_spoken(LONG, RENDERING.scoped_transcript_chars + 1),)

    assert (await _sections(ContextKind.AUTO, *found))[0]["scope"] == (
        await _sections(ContextKind.INDEX, *found)
    )[0]["scope"]


async def test_짧은_전사도_합이_상한을_넘으면_범위를_index_처럼_싣는다() -> None:
    found = (_spoken(SHORT, HALF), _spoken(OTHER, HALF))

    assert (await _sections(ContextKind.AUTO, *found))[0]["scope"] == (
        await _sections(ContextKind.INDEX, *found)
    )[0]["scope"]


async def test_요약이_상한을_넘으면_범위를_index_처럼_싣는다() -> None:
    long = NoteSummary(overview="나" * RENDERING.summary_chars, decisions="결정")
    found = (snapshot(SHORT, summary=long),)

    assert (await _sections(ContextKind.AUTO, *found))[0]["scope"] == (
        await _sections(ContextKind.INDEX, *found)
    )[0]["scope"]


async def test_승인_항목이_한_페이지를_넘으면_승인_지식을_index_처럼_싣는다() -> None:
    found = (snapshot(SHORT),)

    assert (await _sections(ContextKind.AUTO, *found, more=True))[0]["knowledge"] == (
        await _sections(ContextKind.INDEX, *found, more=True)
    )[0]["knowledge"]


async def test_범위를_색인으로_실어도_승인_지식은_따로_고른다() -> None:
    found = (_spoken(LONG, RENDERING.scoped_transcript_chars + 1),)

    assert (await _sections(ContextKind.AUTO, *found))[0]["knowledge"] == (
        await _sections(ContextKind.SCOPED, *found)
    )[0]["knowledge"]


async def test_세_방식이_같은_번호를_붙인다() -> None:
    found = (snapshot(SHORT), _spoken(LONG, RENDERING.scoped_transcript_chars + 1))
    tables = [(await _sections(kind, *found, more=True))[1] for kind in ContextKind]

    assert tables == [tables[0]] * len(tables)
