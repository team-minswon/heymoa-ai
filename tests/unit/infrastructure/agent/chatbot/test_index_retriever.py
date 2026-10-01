"""`context: index` 가 범위와 승인 지식을 색인으로만 싣는지 봅니다. 본문은 도구로 읽습니다."""

from dataclasses import replace
from typing import Any, cast

from heymoa.application.dto.notes import NoteSummary
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.dto.project_knowledge import KnowledgeEntries, KnowledgeItems
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.chat import ContextKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import NOTE_ID, context, turn
from tests.factories.notes import SPOKEN, TITLE, brief, snapshot, workspace
from tests.factories.policies import RENDERING, TURN, tool_deps

PROJECT = "0HZX2K7M9Q4AE"
LONG = "가" * (RENDERING.index_item_chars + 20)


class _Knowledge:
    def __init__(self, items: KnowledgeItems) -> None:
        self._items = items

    async def read_items(self, reader: object, query: object) -> KnowledgeItems:
        return self._items


def _items() -> KnowledgeItems:
    decision = ApprovedItem(
        ApprovedReference(Tsid(1), 1), ProposalKind.DECISION, LONG, True, None, None, None, ()
    )
    task = ApprovedItem(
        ApprovedReference(Tsid(2), 1),
        ProposalKind.ACTION_ITEM,
        "배포 스크립트 고치기",
        True,
        TaskStatus.OPEN,
        None,
        None,
        (),
    )
    return KnowledgeItems(4, KnowledgeEntries((decision, task), False, None))


def _context(summary: NoteSummary | None = None, *, summarized: bool = True) -> AgentContext:
    note = replace(snapshot(NOTE_ID, summarized=summarized), summary=summary) if summary else None
    sources = Sources(
        note=note or snapshot(NOTE_ID, summarized=summarized), notes=workspace(brief(NOTE_ID))
    )
    ctx = replace(
        context(),
        sources=sources,
        turn=turn(note_ids=(NOTE_ID,), project_ids=(PROJECT,)),
    )
    return replace(
        ctx,
        turn=replace(ctx.turn, workspace_id="0HZX2K7M9Q4AD", requested_by_user_id="0HZX2K7M9Q4AC"),
    )


async def _sections(kind: ContextKind, ctx: AgentContext) -> dict[str, str]:
    deps = tool_deps(knowledge=cast(Any, _Knowledge(_items())))
    return dict(await build_retriever(kind, TURN, deps).build_sections(ctx))


async def test_색인은_범위_회의록의_번호_제목_날짜를_싣는다() -> None:
    scope = (await _sections(ContextKind.INDEX, _context()))["scope"]

    assert f"[N1] {TITLE} (2026-07-22, ENDED)" in scope


async def test_색인은_범위_회의록의_전사를_싣지_않는다() -> None:
    scope = (await _sections(ContextKind.INDEX, _context()))["scope"]

    assert SPOKEN not in scope


async def test_색인은_요약_첫머리만_상한까지_싣는다() -> None:
    long = NoteSummary(overview="나" * (RENDERING.index_summary_chars * 2), decisions="결정 전문")
    scope = (await _sections(ContextKind.INDEX, _context(long)))["scope"]

    assert ("나" * (RENDERING.index_summary_chars + 1) in scope, "결정 전문" in scope) == (
        False,
        False,
    )


async def test_요약이_없으면_없다고_싣는다() -> None:
    scope = (await _sections(ContextKind.INDEX, _context(summarized=False)))["scope"]

    assert notes.SUMMARY_PENDING in scope


async def test_색인은_본문을_도구로_읽으라고_알린다() -> None:
    scope = (await _sections(ContextKind.INDEX, _context()))["scope"]

    assert "notes_read" in scope


async def test_색인은_승인_항목_내용을_제목_길이로_자른다() -> None:
    knowledge = (await _sections(ContextKind.INDEX, _context()))["knowledge"]

    assert (LONG in knowledge, "[K1] [DECISION] " + LONG[:10] in knowledge) == (False, True)


async def test_색인도_할_일의_담당_기한_상태를_싣는다() -> None:
    knowledge = (await _sections(ContextKind.INDEX, _context()))["knowledge"]

    assert "배포 스크립트 고치기 (진행 중)" in knowledge


async def test_두_방식이_같은_번호를_붙인다() -> None:
    tables = []
    for kind in (ContextKind.SCOPED, ContextKind.INDEX):
        ctx = _context()
        await _sections(kind, ctx)
        tables.append(ctx.references.to_state())

    assert tables[0] == tables[1]
