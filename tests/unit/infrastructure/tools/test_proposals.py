"""`proposal_open` 이 명제 하나의 판 이력과 인용 발화 앞뒤 전사를 여는가."""

from dataclasses import replace

from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import NoteProposalsDto, ProposalRevisionDto, SpokenLineDto
from heymoa.application.services.chat.chat_references import ChatReferences, ProposalHandle
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.rendering.proposals import revision_line
from heymoa.infrastructure.tools.proposals import (
    build_proposal_open,
    summarize_open,
    target_open,
)
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.factories.policies import PHRASES, RENDERING, tool_deps

NOTE = "0NOTE00000001"
OUTSIDE = "0NOTE00000009"
PROPOSAL = "0K9GVJT2C4Q2A"
AROUND = RENDERING.proposal_window_lines

HISTORY = NoteProposalsDto.from_revisions(
    NOTE,
    [
        (
            PROPOSAL,
            ProposalRevisionDto(
                1, ProposalKind.DECISION, ProposalStatus.OPEN, None, "제출은 11월 3일", (2,)
            ),
        ),
        (
            PROPOSAL,
            ProposalRevisionDto(
                2, ProposalKind.DECISION, ProposalStatus.OPEN, None, "제출은 11월 17일", (40,)
            ),
        ),
    ],
)
LINES = tuple(SpokenLineDto(f"{at}번 발화", at * 1000, "서연", at) for at in range(1, 51))


def _context(sources: Sources, note_id: str = NOTE) -> tuple[AgentContext, str]:
    ctx = replace(context(), sources=sources)
    label = ctx.references.proposals.label_of(ProposalHandle(note_id, PROPOSAL))
    # 지도가 실린 턴처럼 제목도 채웁니다. 도구 호출이 맥락을 직렬화하다 깨지는 자리를 같이 봅니다.
    ctx.references.proposal_titles[label] = "결정 ‘제출일’"
    return ctx, label


def _sources(lines: tuple[SpokenLineDto, ...] = LINES, unreadable: tuple[str, ...] = ()) -> Sources:
    return Sources(
        notes=workspace(brief(NOTE)),
        proposals={NOTE: HISTORY},
        lines=lines,
        unreadable=unreadable,
    )


async def _open(ctx: AgentContext, item: str) -> ToolResult:
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    tool = build_proposal_open(tool_deps(), AROUND)
    message = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "proposal_open",
            "args": {"item": item, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def test_판_이력을_오래된_판부터_싣는다() -> None:
    result = await _open(*_context(_sources()))

    assert result.text.index("1판 · 열림 · 제출은 11월 3일") < result.text.index(
        "2판 · 열림 · 제출은 11월 17일"
    )


async def test_인용_발화를_화자와_시각과_함께_싣는다() -> None:
    result = await _open(*_context(_sources()))

    assert "#40 [00:40] 서연: 40번 발화 (인용)" in result.text


async def test_인용_발화_앞뒤를_정책_줄_수만큼_연다() -> None:
    result = await _open(*_context(_sources()))

    assert (f"#{40 - AROUND} " in result.text, f"#{40 - AROUND - 1} " in result.text) == (
        True,
        False,
    )


async def test_첫_발화_앞으로는_열지_않는다() -> None:
    sources = _sources()

    await _open(*_context(sources))

    assert f"lines:{NOTE}:1-{2 + AROUND}" in sources.asked


async def test_회의_끝을_넘는_구간은_있는_데까지_싣는다() -> None:
    """마지막 발화를 인용해도 뒤 구간은 전사가 있는 데까지입니다."""
    lines = LINES[:40]

    result = await _open(*_context(_sources(lines=lines)))

    assert ("#40 " in result.text, "#41 " in result.text) == (True, False)


async def test_번호표에_없는_번호는_실패로_알린다() -> None:
    ctx, _ = _context(_sources())

    assert (await _open(ctx, "D9")).failed


async def test_워크스페이스_밖_회의의_명제는_열지_않는다() -> None:
    sources = _sources()

    result = await _open(*_context(sources, OUTSIDE))

    assert (result.failed, f"proposals:{OUTSIDE}" in sources.asked) == (True, False)


async def test_피드를_못_읽으면_읽지_못했다고_알린다() -> None:
    result = await _open(*_context(_sources(unreadable=(NOTE,))))

    assert result.failed and "읽지 못했습니다" in result.text


async def test_사라진_명제는_실패로_알린다() -> None:
    sources = Sources(notes=workspace(brief(NOTE)), proposals={NOTE: NoteProposalsDto(NOTE)})

    assert (await _open(*_context(sources))).failed


async def test_이력을_연_회의를_근거로_기록한다() -> None:
    ctx, label = _context(_sources())

    await _open(ctx, label)

    assert NOTE in ctx.read_notes


def test_단계_줄은_무엇을_여는지_말한다() -> None:
    references = ChatReferences()
    handle = ProposalHandle(NOTE, PROPOSAL)
    label = references.proposals.label_of(handle)
    references.proposal_titles[label] = "결정 ‘스토어 제출일’"

    assert summarize_open({"item": label}, references) == "결정 ‘스토어 제출일’ 바뀐 과정 보기"


def test_지도에_없던_번호는_이름만_말한다() -> None:
    assert summarize_open({"item": "D1"}, ChatReferences()) == "요약이 바뀐 과정 보기"


def test_칩은_명제가_딸린_회의를_가리킨다() -> None:
    references = ChatReferences()
    label = references.proposals.label_of(ProposalHandle(NOTE, PROPOSAL))

    target = target_open({"item": label}, references)

    assert target is not None and target.id == NOTE


def test_닫힌_판은_닫힌_이유를_이력에_싣는다() -> None:
    closed = ProposalRevisionDto(
        2, ProposalKind.DECISION, ProposalStatus.CLOSED, CloseReason.RETRACTED, "철회", ()
    )

    assert revision_line(closed, PHRASES) == "- 2판 · 닫힘(철회) · 철회"
