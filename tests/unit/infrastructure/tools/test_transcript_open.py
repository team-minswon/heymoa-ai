"""전사 열기가 무엇을 싣고, 열 수 없을 때 턴을 죽이지 않고 무엇을 알리나."""

from dataclasses import replace

from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import MeetingStatus, NoteSnapshot, SpokenLine
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.tools.transcripts import build_transcript_open
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import DEFAULT_SUMMARY, brief, workspace
from tests.factories.policies import RENDERING

NOTE_ID = "0NOTEA0000001"
OTHER_ID = "0NOTEB0000001"
LINES = tuple(SpokenLine(f"말{at}", start_ms=at * 60_000, speaker="다인") for at in range(100))
MEETING = NoteSnapshot(NOTE_ID, "출시 회의", MeetingStatus.ENDED, LINES, DEFAULT_SUMMARY)


def _context(note: NoteSnapshot | None = MEETING) -> AgentContext:
    return replace(context(), sources=Sources(note=note, notes=workspace(brief(NOTE_ID))))


async def _open(args: dict[str, object], ctx: AgentContext | None = None) -> ToolResult:
    ctx = ctx or _context()
    args = {"note": ctx.references.notes.label_of(NOTE_ID), **args}
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    message = await build_transcript_open(RENDERING).ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "transcript_open",
            "args": {**args, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def test_시각의_줄과_앞뒤_정책_줄_수를_화자와_함께_연다() -> None:
    around = RENDERING.transcript_open_lines
    result = await _open({"at": ["41:00"]})

    assert [line for line in result.text.splitlines() if line.startswith("[")] == [
        f"[{minute:02d}:00] 다인: 말{minute}" for minute in range(41 - around, 41 + around + 1)
    ]


async def test_줄_수를_주면_그만큼_연다() -> None:
    result = await _open({"at": ["41:00"], "lines": 1})

    assert "말39" not in result.text and "말40" in result.text


async def test_여러_시각은_한_결과에_구간별로_연다() -> None:
    result = await _open({"at": ["10:00", "80:00"], "lines": 0})

    assert result.text.endswith("[10:00] 다인: 말10\n…\n[80:00] 다인: 말80")


async def test_시_분_초로_적은_시각도_연다() -> None:
    result = await _open({"at": ["1:20:00"], "lines": 0})

    assert "말80" in result.text


async def test_회의에_없는_시각은_턴을_잇고_못_연_시각을_알린다() -> None:
    result = await _open({"at": ["10:00", "300:00"]})

    assert (result.failed, "300:00" in result.notice) == (False, True)


async def test_시각을_하나도_못_열면_실패로_알린다() -> None:
    result = await _open({"at": ["300:00"]})

    assert result.failed


async def test_시각이_아닌_값은_다시_부르라고_한다() -> None:
    result = await _open({"at": ["어제"]})

    assert result.failed


async def test_목록에_없는_번호는_열지_않는다() -> None:
    result = await _open({"note": "N9", "at": ["10:00"]})

    assert result.failed


async def test_워크스페이스_밖_회의는_열지_않는다() -> None:
    ctx = _context()
    label = ctx.references.notes.label_of(OTHER_ID)

    result = await _open({"note": label, "at": ["10:00"]}, ctx)

    assert result.failed


async def test_회의를_못_읽으면_턴을_잇고_못_읽었다고_알린다() -> None:
    result = await _open({"at": ["10:00"]}, _context(note=None))

    assert result.failed


async def test_연_회의는_근거_줄에_선다() -> None:
    ctx = _context()

    await _open({"at": ["10:00"]}, ctx)

    assert NOTE_ID in ctx.read_notes
