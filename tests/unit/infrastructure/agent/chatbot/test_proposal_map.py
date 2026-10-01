"""범위 회의의 명제 지도를 싣는가.

지도는 번호·종류·상태·내용 첫 줄만 싣고 본문과 인용은 `proposal_open` 이 엽니다. 스위치가
꺼져 있으면 피드를 읽지도 않습니다.
"""

from dataclasses import replace

from heymoa.application.dto.notes import NoteProposals, ProposalRevision
from heymoa.application.policies.chat import ContextKind, ProposalMapSpec, TurnLimits
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import PROPOSALS
from heymoa.infrastructure.runtime import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context, turn
from tests.factories.notes import brief, snapshot, workspace
from tests.factories.policies import TURN, tool_deps

FIRST, SECOND = "0NOTE00000001", "0NOTE00000002"
ON = ProposalMapSpec(enabled=True)


def _revision(
    number: int,
    content: str,
    *,
    kind: ProposalKind = ProposalKind.DECISION,
    reason: CloseReason | None = None,
) -> ProposalRevision:
    status = ProposalStatus.CLOSED if reason else ProposalStatus.OPEN
    return ProposalRevision(number, kind, status, reason, content, (10,))


def _proposals(note_id: str, *revisions: tuple[str, ProposalRevision]) -> NoteProposals:
    return NoteProposals.from_revisions(note_id, revisions)


REVERSED = _proposals(
    FIRST,
    ("0K9GVJT2C4Q2A", _revision(1, "앱 스토어 제출은 11월 3일")),
    ("0K9GVJT2C4Q2A", _revision(2, "앱 스토어 제출은 11월 17일")),
    ("0K9GVJT2C4Q2B", _revision(1, "스크린샷 준비", kind=ProposalKind.ACTION_ITEM)),
    (
        "0K9GVJT2C4Q2B",
        _revision(2, "스크린샷 준비", kind=ProposalKind.ACTION_ITEM, reason=CloseReason.RETRACTED),
    ),
)


def _context(sources: Sources, *note_ids: str) -> AgentContext:
    return replace(context(), sources=sources, turn=turn(note_ids=note_ids))


def _sources(*proposals: NoteProposals, unreadable: tuple[str, ...] = ()) -> Sources:
    notes = workspace(*(brief(note_id) for note_id in (FIRST, SECOND)))
    return Sources(
        snapshot(FIRST),
        notes,
        proposals={each.note_id: each for each in proposals},
        unreadable=unreadable,
    )


async def _section(
    sources: Sources, *note_ids: str, spec: ProposalMapSpec = ON, limits: TurnLimits = TURN
) -> str:
    retriever = build_retriever(ContextKind.SCOPED, limits, tool_deps(), spec)
    return (await retriever.build_sections(_context(sources, *note_ids)))[PROPOSALS]


async def test_지도는_최신_판의_상태와_내용을_싣는다() -> None:
    section = await _section(_sources(REVERSED), FIRST)

    assert "- [D1] 결정 · 열림 · 앱 스토어 제출은 11월 17일 · 1번 바뀜" in section


async def test_닫힌_명제는_닫힌_이유를_싣는다() -> None:
    section = await _section(_sources(REVERSED), FIRST)

    assert "- [D2] 할 일 · 닫힘(철회) · 스크린샷 준비" in section


async def test_지도는_옛_판의_내용을_싣지_않는다() -> None:
    section = await _section(_sources(REVERSED), FIRST)

    assert "11월 3일" not in section


async def test_지도는_자료_태그로_감싼다() -> None:
    section = await _section(_sources(REVERSED), FIRST)

    assert section.startswith('<evidence name="proposals">')


async def test_스위치가_꺼져_있으면_피드를_읽지_않는다() -> None:
    sources = _sources(REVERSED)

    await _section(sources, FIRST, spec=ProposalMapSpec())

    assert not any(each.startswith("proposals:") for each in sources.asked)


async def test_명제가_없는_회의는_지도를_비운다() -> None:
    """실시간 lane 이 안 돈 회의는 요약·전사 경로로 답합니다."""
    assert await _section(_sources(), FIRST) == ""


async def test_피드를_못_읽은_회의는_읽지_못했다고_싣는다() -> None:
    section = await _section(_sources(REVERSED, unreadable=(FIRST,)), FIRST)

    assert "명제를 지금 읽지 못했습니다" in section


async def test_범위_밖_회의의_피드는_읽지_않는다() -> None:
    sources = _sources(REVERSED)

    await _section(sources, FIRST)

    assert f"proposals:{SECOND}" not in sources.asked


async def test_상한을_넘으면_실은_수와_전체_수를_밝힌다() -> None:
    limits = TURN.model_copy(
        update={"rendering": TURN.rendering.model_copy(update={"proposal_map_items": 1})}
    )

    section = await _section(_sources(REVERSED), FIRST, limits=limits)

    assert "명제 2개 중 1개만 실었습니다" in section


async def test_번호는_범위_순서대로_이어_붙는다() -> None:
    second = _proposals(SECOND, ("0K9GVJT2C4Q2C", _revision(1, "다음 회의 결정")))

    section = await _section(_sources(REVERSED, second), FIRST, SECOND)

    assert "- [D3] 결정 · 열림 · 다음 회의 결정" in section


async def test_내용은_첫_줄을_상한까지만_싣는다() -> None:
    long = _proposals(FIRST, ("0K9GVJT2C4Q2A", _revision(1, "가" * 300 + "\n둘째 줄")))

    section = await _section(_sources(long), FIRST)

    assert "가" * (TURN.rendering.proposal_content_chars + 1) not in section


async def test_지도가_실은_명제의_제목을_번호표에_남긴다() -> None:
    """단계 줄이 「결정 ‘…’ 이력 보기」 처럼 무엇을 여는지 말하는 재료입니다."""
    ctx = _context(_sources(REVERSED), FIRST)
    retriever = build_retriever(ContextKind.SCOPED, TURN, tool_deps(), ON)

    await retriever.build_sections(ctx)

    assert ctx.references.proposal_titles["D1"] == "결정 ‘앱 스토어 제출은 11월 17일’"
