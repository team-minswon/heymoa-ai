"""자료 읽기의 오류가 뒤의 불필요한 조회를 시작하지 않는지 확인합니다."""

import asyncio
from dataclasses import replace
from typing import Any

import pytest

from heymoa.application.dto.notes import NoteSnapshotDto, SpokenLineDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.services.chat.chat_references import ProposalHandle
from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.tools.transcripts import build_transcripts_search
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.factories.policies import PHRASES, RENDERING, tool_deps
from tests.unit.infrastructure.agent.chatbot.test_turn_map import _context as map_context
from tests.unit.infrastructure.agent.chatbot.test_turn_map import _items
from tests.unit.infrastructure.tools.test_proposals import HISTORY, LINES, NOTE, PROPOSAL, _open
from tests.unit.infrastructure.tools.test_transcript_passages import (
    FIRST,
    MEETING,
    _call,
    _hit,
    _Search,
)


class _Probe:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.calls: list[str] = []

    async def read(self, key: str) -> None:
        first = not self.calls
        self.calls.append(key)
        await asyncio.sleep(0)
        if first:
            raise self.error


class _Sources(Sources):
    def __init__(self, probe: _Probe) -> None:
        super().__init__(
            notes=workspace(brief(NOTE), brief(MEETING.note_id), brief("0NOTEA0000002")),
            proposals={NOTE: HISTORY},
            lines=LINES,
        )
        self.probe = probe

    async def note(self, note_id: str) -> NoteSnapshotDto:
        await self.probe.read(note_id)
        return replace(MEETING, note_id=note_id)

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        await self.probe.read(f"{first}-{last}")
        return await super().read_lines(note_id, first=first, last=last)


class _Knowledge:
    def __init__(self, probe: _Probe) -> None:
        self.probe = probe

    async def read_items(self, reader: object, query: KnowledgeItemsReadDto) -> KnowledgeItemsDto:
        await self.probe.read(str(query.kind))
        return _items()


async def _exercise(kind: str, probe: _Probe) -> str:
    ctx = map_context() if kind == "approved" else context()
    source = TurnScopedContext(_Sources(probe), ctx.reads)
    ctx = replace(ctx, sources=source)
    try:
        if kind == "windows":
            label = ctx.references.proposals.label_of(ProposalHandle(NOTE, PROPOSAL))
            return (await _open(ctx, label)).text
        if kind == "approved":
            sections = await TurnMap(RENDERING, _Knowledge(probe), PHRASES).build_sections(ctx)  # type: ignore[arg-type]
            return sections["knowledge"]
        first = _hit(FIRST)
        second = replace(first, hit=replace(first.hit, note_id="0NOTEA0000002"))
        labels = [ctx.references.notes.label_of(hit.hit.note_id) for hit in (first, second)]
        search: Any = _Search({"제출": [first, second]})
        result = await _call(
            build_transcripts_search(tool_deps(search=search), RENDERING),
            ctx,
            "transcripts_search",
            {"queries": ["제출"], "notes": labels},
        )
        return result.text + result.notice
    finally:
        for _ in range(10):
            await asyncio.sleep(0)
        await source.aclose()


@pytest.mark.parametrize("kind", ["windows", "transcripts", "approved"])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_자료_읽기의_예상밖_오류와_취소는_뒤_자료를_시작하지_않는다(
    kind: str, cancelled: bool
) -> None:
    error = asyncio.CancelledError() if cancelled else RuntimeError("첫 자료 오류")
    probe = _Probe(error)
    with pytest.raises(type(error)):
        await _exercise(kind, probe)
    assert len(probe.calls) == 1


@pytest.mark.parametrize(
    ("kind", "missing", "preserved"),
    [
        ("windows", "이 구간의 전사를 지금 읽지 못했습니다", "#40 [00:40] 서연: 40번 발화 (인용)"),
        ("transcripts", "현재 원문과 화자는 확인하지 못했습니다", FIRST),
        ("approved", "읽지 못했습니다", "배포 스크립트 고치기"),
    ],
)
async def test_예상된_자료_실패는_다른_근거와_미확인_안내를_보존한다(
    kind: str, missing: str, preserved: str
) -> None:
    error = (
        KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
        if kind == "approved"
        else ContextUnavailableError("첫 자료 읽기 불가")
    )
    probe = _Probe(error)
    body = await _exercise(kind, probe)
    assert (len(probe.calls), missing in body, preserved in body) == (2, True, True)
