"""색인 조각의 보존과 원문 확인 상태를 서로 바꾸지 않습니다."""

import asyncio
from dataclasses import replace

import pytest
from langchain_core.messages import ToolMessage

from heymoa.application.dto.notes import NoteSnapshotDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.search import SearchHitVo
from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.tools.transcripts import build_transcripts_search, tool_specs
from tests.doubles.ports import Sources
from tests.factories.notes import brief, workspace
from tests.factories.policies import PHRASES, RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_transcript_passages import (
    FIRST,
    MEETING,
    NOTE_ID,
    _call,
    _context,
    _hit,
    _runtime,
    _Search,
)


async def test_검색_영건은_원문을_조회하지_않고_읽기_실패와_구분한다() -> None:
    sources = Sources(notes=workspace(brief(NOTE_ID)))
    ctx = replace(_context(), sources=sources)
    label = ctx.references.notes.label_of(NOTE_ID)
    tool = build_transcripts_search(tool_deps(search=_Search({})), RENDERING)

    result = await _call(tool, ctx, "transcripts_search", {"queries": ["제출"], "notes": [label]})

    assert (result.failed, result.found, result.text, sources.asked, ctx.read_notes) == (
        False,
        0,
        "",
        [ctx.turn.workspace_id],
        {},
    )


async def test_읽힌_전사가_영행이면_색인_조각은_남기되_읽기_실패를_만들지_않는다() -> None:
    ctx = replace(
        _context(),
        sources=Sources(note=replace(MEETING, lines=()), notes=workspace(brief(NOTE_ID))),
    )
    tool = build_transcripts_search(tool_deps(search=_Search({"제출": [_hit(FIRST)]})), RENDERING)

    result = await _call(tool, ctx, "transcripts_search", {"queries": ["제출"]})

    assert (
        result.failed,
        result.found,
        FIRST in result.text,
        f"서연: {FIRST}" in result.text,
        "회의는 색인으로 찾았지만" in result.notice,
    ) == (False, 1, True, False, False)


async def test_잘린_두_회의의_실패_범위도_모델_안내에_함께_남는다() -> None:
    unread = ("0NOTEB0000002", "0NOTEC0000003")

    class PartlyUnreadable(Sources):
        async def note(self, note_id: str) -> NoteSnapshotDto:
            if note_id in unread:
                raise ContextUnavailableError("원문 조회 실패")
            return await super().note(note_id)

    ctx = replace(
        _context(),
        sources=PartlyUnreadable(
            note=MEETING, notes=workspace(*(brief(each) for each in (NOTE_ID, *unread)))
        ),
    )
    ctx.references.notes.label_of("0NOTED0000004")
    for note_id in (NOTE_ID, *unread):
        ctx.references.notes.label_of(note_id)
    hits = [_hit(FIRST)] + [
        RetrievedHitDto(
            SearchHitVo(each, "검수는 금요일입니다", 0), frozenset({RetrievalChannel.TRIGRAM})
        )
        for each in unread
    ]
    limits = RENDERING.model_copy(update={"tool_result_chars": len("서연" + FIRST)})
    tool = build_transcripts_search(tool_deps(search=_Search({"제출": hits})), limits)
    message = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "transcripts_search",
            "args": {"queries": ["제출"], "runtime": _runtime(ctx)},
        }
    )
    assert isinstance(message, ToolMessage)
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    output = normalize_output(ToolCatalog(tool_specs(limits)), message)

    assert (
        result.found,
        FIRST in result.text,
        "검수는 금요일입니다" in result.text,
        "N3, N4 회의는 색인으로 찾았지만" in str(output.content),
        "N2 회의는 색인으로 찾았지만" in str(output.content),
        "색인 조각만 실었습니다" in str(output.content),
        PHRASES[transcripts.LINES_OMITTED].format(count=2) in str(output.content),
    ) == (3, True, False, True, False, False, True)


async def test_원문의_예상밖_예외는_색인_성공으로_숨기지_않는다() -> None:
    error = RuntimeError("원문 변환 결함")

    class Broken(Sources):
        async def note(self, note_id: str) -> NoteSnapshotDto:
            raise error

    ctx = replace(_context(), sources=Broken(notes=workspace(brief(NOTE_ID))))
    tool = build_transcripts_search(tool_deps(search=_Search({"제출": [_hit(FIRST)]})), RENDERING)

    with pytest.raises(RuntimeError) as raised:
        await _call(tool, ctx, "transcripts_search", {"queries": ["제출"]})

    assert (raised.value is error, ctx.read_notes) == (True, {})


async def test_원문_대기중_취소는_색인_성공이나_읽기_실패로_접지_않는다() -> None:
    entered = asyncio.Event()
    finished = asyncio.Event()

    class Waiting(Sources):
        async def note(self, note_id: str) -> NoteSnapshotDto:
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                finished.set()
            return MEETING

    ctx = replace(_context(), sources=Waiting(notes=workspace(brief(NOTE_ID))))
    tool = build_transcripts_search(tool_deps(search=_Search({"제출": [_hit(FIRST)]})), RENDERING)

    async with asyncio.timeout(5):
        task = asyncio.create_task(_call(tool, ctx, "transcripts_search", {"queries": ["제출"]}))
        try:
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert (finished.is_set(), ctx.read_notes) == (True, {})
