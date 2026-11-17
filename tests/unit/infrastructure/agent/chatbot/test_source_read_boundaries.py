"""외부 취소와 다른 턴은 구분하고, 순차 읽기의 번호 순서를 보존합니다."""

import asyncio
from dataclasses import replace
from typing import cast

import pytest

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import KnowledgeItemsDto, KnowledgeItemsReadDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge.project_knowledge import ProjectKnowledge
from heymoa.application.services.chat.chat_references import ProposalHandle
from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.tools.transcripts import build_transcripts_search
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context
from tests.factories.policies import PHRASES, RENDERING, tool_deps
from tests.unit.infrastructure.agent.chatbot.test_sequential_source_reads import (
    _Knowledge,
    _Probe,
    _Sources,
)
from tests.unit.infrastructure.agent.chatbot.test_turn_map import PROJECT, _items
from tests.unit.infrastructure.agent.chatbot.test_turn_map import _context as map_context
from tests.unit.infrastructure.tools.test_proposals import NOTE, PROPOSAL, _open
from tests.unit.infrastructure.tools.test_transcript_passages import FIRST, _call, _hit, _Search


class _Gate(_Probe):
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def read(self, key: str) -> None:
        first = not self.calls
        self.calls.append(key)
        if first:
            self.entered.set()
            await self.release.wait()


def _setup(
    kind: str, gate: _Gate, turn_id: str = "0TURN00000001"
) -> tuple[AgentContext, TurnScopedContext]:
    ctx = map_context() if kind == "approved" else context()
    source = TurnScopedContext(_Sources(gate), ctx.reads)
    return replace(ctx, sources=source, turn=replace(ctx.turn, turn_id=turn_id)), source


async def _read(kind: str, ctx: AgentContext, gate: _Gate) -> str:
    if kind == "windows":
        label = ctx.references.proposals.label_of(ProposalHandle(NOTE, PROPOSAL))
        return (await _open(ctx, label)).text
    if kind == "approved":
        sections = await TurnMap(
            RENDERING, cast(ProjectKnowledge, _Knowledge(gate)), PHRASES
        ).build_sections(ctx)
        return sections["knowledge"]
    first = _hit(FIRST)
    second = replace(first, hit=replace(first.hit, note_id="0NOTEA0000002"))
    labels = [ctx.references.notes.label_of(hit.hit.note_id) for hit in (first, second)]
    result = await _call(
        build_transcripts_search(tool_deps(search=_Search({"제출": [first, second]})), RENDERING),
        ctx,
        "transcripts_search",
        {"queries": ["제출"], "notes": labels},
    )
    return result.text + result.notice


@pytest.mark.parametrize("kind", ["windows", "transcripts", "approved"])
async def test_외부_작업_취소_뒤에는_첫_자료가_끝나도_후속_자료를_시작하지_않는다(
    kind: str,
) -> None:
    gate = _Gate()
    ctx, source = _setup(kind, gate)
    async with asyncio.timeout(5):
        task = asyncio.create_task(_read(kind, ctx, gate))
        try:
            await gate.entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            gate.release.set()
            # 먼저 대기한 조회가 있다면 이 자리보다 앞서 실행됩니다.
            async with ctx.reads:
                pass
        finally:
            gate.release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await source.aclose()

    assert len(gate.calls) == 1


async def test_전사_한_턴이_원문을_기다려도_다른_턴은_같은_회의를_독립적으로_읽는다() -> None:
    gate = _Gate()
    first_ctx, first_source = _setup("transcripts", gate)
    second_ctx, second_source = _setup("transcripts", gate, "0TURN00000002")
    async with asyncio.timeout(5):
        first = asyncio.create_task(_read("transcripts", first_ctx, gate))
        try:
            await gate.entered.wait()
            second = await _read("transcripts", second_ctx, gate)
            observed = (first.done(), FIRST in second, len(gate.calls))
        finally:
            gate.release.set()
            await first
            await first_source.aclose()
            await second_source.aclose()

    assert observed == (False, True, 3)


async def test_초기_승인_목록은_선택_프로젝트별_항목과_업무_순서대로_번호를_유지한다() -> None:
    projects = ("0HZX2K7M9Q4AF", PROJECT)
    ctx = map_context()
    ctx = replace(ctx, turn=replace(ctx.turn, project_ids=projects))
    calls: list[tuple[str, ProposalKind | None]] = []

    class OrderedKnowledge:
        async def read_items(
            self, reader: object, query: KnowledgeItemsReadDto
        ) -> KnowledgeItemsDto:
            project = str(query.project_id)
            calls.append((project, query.kind))
            number = len(calls)
            value = _items()
            item = value.page.items[1 if query.kind is ProposalKind.ACTION_ITEM else 0]
            item = replace(
                item, reference=ApprovedReferenceDto(Tsid(number), 2), content=f"항목 {number}"
            )
            return replace(
                value,
                approval_version=7 if project == projects[0] else 9,
                page=replace(value.page, items=(item,)),
            )

    sections = await TurnMap(
        RENDERING, cast(ProjectKnowledge, OrderedKnowledge()), PHRASES
    ).build_sections(ctx)
    body = sections["knowledge"]
    handles = [ctx.references.items.item_at(f"K{number}") for number in range(1, 5)]
    assert (
        calls,
        [
            (
                handle.project_id,
                handle.approval_version,
                handle.reference.id,
                handle.reference.revision,
            )
            for handle in handles
            if handle is not None
        ],
        [body.index(f"[K{number}]") for number in range(1, 5)]
        == sorted(body.index(f"[K{number}]") for number in range(1, 5)),
    ) == (
        [
            (projects[0], None),
            (projects[0], ProposalKind.ACTION_ITEM),
            (projects[1], None),
            (projects[1], ProposalKind.ACTION_ITEM),
        ],
        [
            (projects[0], 7, Tsid(1), 2),
            (projects[0], 7, Tsid(2), 2),
            (projects[1], 9, Tsid(3), 2),
            (projects[1], 9, Tsid(4), 2),
        ],
        True,
    )
