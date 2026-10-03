"""턴 지도가 범위와 승인 지식을 번호·제목·첫머리로만 싣는지 봅니다. 본문은 도구로 읽습니다."""

from dataclasses import replace
from typing import Any, cast

from heymoa.application.dto.notes import NoteSummaryDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import KnowledgeEntriesDto, KnowledgeItemsDto
from heymoa.application.identifiers.tsid import Tsid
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
    def __init__(self, items: KnowledgeItemsDto) -> None:
        self._items = items

    async def read_items(self, reader: object, query: object) -> KnowledgeItemsDto:
        return self._items


def _items() -> KnowledgeItemsDto:
    decision = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(1), 1), ProposalKind.DECISION, LONG, True, None, None, None, ()
    )
    task = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(2), 1),
        ProposalKind.ACTION_ITEM,
        "배포 스크립트 고치기",
        True,
        TaskStatus.OPEN,
        None,
        None,
        (),
    )
    return KnowledgeItemsDto(4, KnowledgeEntriesDto((decision, task), False, None))


def _context(summary: NoteSummaryDto | None = None, *, summarized: bool = True) -> AgentContext:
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


async def _sections(ctx: AgentContext) -> dict[str, str]:
    deps = tool_deps(knowledge=cast(Any, _Knowledge(_items())))
    return dict(await build_retriever(TURN, deps).build_sections(ctx))


async def test_지도는_범위_회의록의_번호_제목_날짜를_싣는다() -> None:
    scope = (await _sections(_context()))["scope"]

    assert f"[N1] {TITLE} (2026-07-22, ENDED)" in scope


async def test_지도는_범위_회의록의_전사를_싣지_않는다() -> None:
    scope = (await _sections(_context()))["scope"]

    assert SPOKEN not in scope


async def test_지도는_요약_첫머리만_상한까지_싣는다() -> None:
    long = NoteSummaryDto(
        overview="나" * (RENDERING.index_summary_chars * 2), decisions="결정 전문"
    )
    scope = (await _sections(_context(long)))["scope"]

    assert ("나" * (RENDERING.index_summary_chars + 1) in scope, "결정 전문" in scope) == (
        False,
        False,
    )


async def test_요약이_없으면_없다고_싣는다() -> None:
    scope = (await _sections(_context(summarized=False)))["scope"]

    assert notes.SUMMARY_PENDING in scope


async def test_지도는_본문을_도구로_읽으라고_알린다() -> None:
    scope = (await _sections(_context()))["scope"]

    assert "transcripts_search" in scope


async def test_지도는_승인_항목_내용을_제목_길이로_자른다() -> None:
    knowledge = (await _sections(_context()))["knowledge"]

    assert (LONG in knowledge, "[K1] [DECISION] " + LONG[:10] in knowledge) == (False, True)


async def test_지도도_할_일의_담당_기한_상태를_싣는다() -> None:
    knowledge = (await _sections(_context()))["knowledge"]

    assert "배포 스크립트 고치기 (진행 중)" in knowledge


async def test_턴_앞에는_명제_피드를_읽지_않는다() -> None:
    """명제는 proposals_search 와 proposal_open 으로만 꺼냅니다. 턴마다 회의 피드를 처음부터 읽지 않습니다."""
    ctx = _context()

    await _sections(ctx)

    assert [
        each for each in cast(Sources, ctx.sources).asked if each.startswith("proposals:")
    ] == []
