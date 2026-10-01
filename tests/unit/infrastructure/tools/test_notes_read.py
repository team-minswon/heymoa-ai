"""긴 회의록을 앞부분만 잘라 싣지 않는가. 짧으면 통째로, 길면 질의로 그 회의 안을 찾아 읽습니다."""

from dataclasses import replace

from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import MeetingStatus, NoteSnapshot, SpokenLine
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.notes import build_notes_read
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import DEFAULT_SUMMARY, brief, snapshot, workspace
from tests.factories.policies import RENDERING, tool_deps

NOTE_ID = "0NOTEA0000001"
FILLER = "다음 주 일정은 그대로 갑니다. 회고는 금요일에 합니다."
FIRST = "앱 스토어 제출은 11월 3일로 하겠습니다."
LATER = "아까 말한 11월 3일은 취소할게요. 제출은 11월 17일로 다시 잡겠습니다."


def _long_meeting() -> NoteSnapshot:
    """전사가 `note_chars` 를 넘는 회의입니다. 번복은 앞부분 상한 밖, 뒤쪽에 있습니다."""
    texts = [FILLER] * 20 + [FIRST] + [FILLER] * 300 + [LATER] + [FILLER] * 5
    lines = tuple(
        SpokenLine(text, start_ms=at * 30_000, speaker="서연") for at, text in enumerate(texts)
    )
    return NoteSnapshot(NOTE_ID, "출시 회의", MeetingStatus.ENDED, lines, DEFAULT_SUMMARY)


def _context(note: NoteSnapshot) -> AgentContext:
    return replace(context(), sources=Sources(note=note, notes=workspace(brief(NOTE_ID))))


async def _read(note: NoteSnapshot, query: str | None = None) -> ToolResult:
    ctx = _context(note)
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    args: dict[str, object] = {"note": ctx.references.notes.label_of(NOTE_ID)}
    if query is not None:
        args["query"] = query
    tool = build_notes_read(tool_deps(), RENDERING)
    message = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "notes_read",
            "args": {**args, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def test_긴_전사는_질의가_없으면_앞부분도_싣지_않는다() -> None:
    """앞부분만 실으면 모델이 거기서 답을 찾다 「없습니다」 라고 합니다."""
    result = await _read(_long_meeting())

    assert FILLER not in result.text


async def test_긴_전사는_질의로_찾으라고_안내한다() -> None:
    result = await _read(_long_meeting())

    assert "query" in result.notice


async def test_긴_전사도_요약은_싣는다() -> None:
    result = await _read(_long_meeting())

    assert DEFAULT_SUMMARY.decisions in result.text


async def test_질의를_주면_뒤쪽의_번복까지_시간순으로_싣는다() -> None:
    """바뀐 값이 뒤쪽에 있어도 보이고, 옛 값이 앞에 서야 나중 것을 지금 기준으로 고릅니다."""
    text = (await _read(_long_meeting(), query="제출일")).text

    assert FIRST in text and LATER in text and text.index(FIRST) < text.index(LATER)


async def test_질의로_찾아도_요약의_할_일은_버리지_않는다() -> None:
    """할 일이 요약에만 있는 회의에서 질의 결과가 요약을 버려 「할 일이 없다」고 답했습니다."""
    text = (await _read(_long_meeting(), query="소라 할 일")).text

    assert DEFAULT_SUMMARY.action_items in text


async def test_찾은_대목에는_발화_시각을_단다() -> None:
    text = (await _read(_long_meeting(), query="제출일")).text

    assert "[2:40:30] 서연: " + LATER in text


async def test_찾은_대목은_나중_말이_지금_기준이라고_안내한다() -> None:
    result = await _read(_long_meeting(), query="제출일")

    assert "나중 것이 지금 기준" in result.notice


async def test_찾지_못하면_못_찾았다고_안내한다() -> None:
    result = await _read(_long_meeting(), query="다크 모드")

    assert result.found == 0


async def test_짧은_전사도_질의가_없으면_싣지_않는다() -> None:
    """통째로 실은 전사는 모델이 전부로 믿습니다. 회의가 짧아도 발언은 질의로 찾습니다."""
    result = await _read(snapshot(NOTE_ID))

    assert ("배포 스크립트를 고칩시다" in result.text, bool(result.notice)) == (False, True)
