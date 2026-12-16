"""전사 한 걸음이 출발 시각의 앞뒤와 그 회의에서 찾는 것과 가까운 줄을 싣고, 열 수 없을 때 턴을 죽이지 않고 무엇을 알리나."""

from collections.abc import Sequence
from dataclasses import replace

from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import MeetingStatus, NoteSnapshotDto, SpokenLineDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.tools.transcripts import build_transcript_hop
from heymoa.infrastructure.turn_context import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import DEFAULT_SUMMARY, brief, workspace
from tests.factories.policies import RENDERING

NOTE_ID = "0NOTEA0000001"
OTHER_ID = "0NOTEB0000001"
LINES = tuple(SpokenLineDto(f"말{at}", start_ms=at * 60_000, speaker="다인") for at in range(100))
MEETING = NoteSnapshotDto(NOTE_ID, "출시 회의", MeetingStatus.ENDED, LINES, DEFAULT_SUMMARY)


class _Search(TranscriptReader):
    """정해 둔 분(分)의 줄을 그 순서대로 돌려줍니다. 받은 범위를 남깁니다."""

    def __init__(self, minutes: Sequence[int] = (), *, breaks: bool = False) -> None:
        self._minutes = minutes
        self._breaks = breaks
        self.scopes: list[NoteScopeVo] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.scopes.append(scope)
        if self._breaks:
            raise SearchUnavailableError("검색이 내려갔습니다")
        hits = [SearchHitVo(NOTE_ID, f"말{at}", at * 60_000) for at in self._minutes]
        return [RetrievedHitDto(each, frozenset({RetrievalChannel.VECTOR})) for each in hits][
            :limit
        ]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(note_ids)


def _context(note: NoteSnapshotDto | None = MEETING) -> AgentContext:
    return replace(context(), sources=Sources(note=note, notes=workspace(brief(NOTE_ID))))


async def _hop(
    args: dict[str, object], ctx: AgentContext | None = None, search: _Search | None = None
) -> ToolResult:
    ctx = ctx or _context()
    args = {"note": ctx.references.notes.label_of(NOTE_ID), "looking_for": "출시일", **args}
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    message = await build_transcript_hop(search or _Search(), RENDERING).ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "transcript_hop",
            "args": {**args, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


def _stamped(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("[")]


async def test_출발_시각의_줄과_앞뒤_정책_줄_수를_화자와_함께_연다() -> None:
    around = RENDERING.hop_window_lines
    result = await _hop({"at": "41:00"})

    assert _stamped(result.text) == [
        f"[{minute:02d}:00] 다인: 말{minute}" for minute in range(41 - around, 41 + around + 1)
    ]


async def test_그_회의에서_찾는_것과_가까운_줄을_검색_순서로_앞뒤_구간_밖에서만_싣는다() -> None:
    result = await _hop({"at": "41:00"}, search=_Search((80, 41, 12)))

    assert _stamped(result.text)[-2:] == ["[80:00] 다인: 말80", "[12:00] 다인: 말12"]


async def test_가까운_줄은_그_회의_안에서만_찾는다() -> None:
    search = _Search((80,))

    await _hop({"at": "41:00"}, search=search)

    assert [scope.note_ids for scope in search.scopes] == [(NOTE_ID,)]


async def test_가까운_줄은_정책_수까지만_싣는다() -> None:
    minutes = tuple(range(60, 60 + RENDERING.hop_neighbors + 5))
    result = await _hop({"at": "10:00"}, search=_Search(minutes))

    assert (
        len(_stamped(result.text)) == 2 * RENDERING.hop_window_lines + 1 + RENDERING.hop_neighbors
    )


async def test_검색이_내려가도_앞뒤는_열고_가까운_줄을_못_찾았다고_알린다() -> None:
    result = await _hop({"at": "41:00"}, search=_Search(breaks=True))

    assert (result.failed, "[41:00] 다인: 말41" in result.text, result.notice != "") == (
        False,
        True,
        True,
    )


async def test_회의에_없는_시각은_실패로_알리고_범위를_밝힌다() -> None:
    result = await _hop({"at": "300:00"})

    assert (result.failed, "300:00" in result.text) == (True, True)


async def test_시각이_아닌_값은_다시_부르라고_한다() -> None:
    result = await _hop({"at": "어제"})

    assert result.failed


async def test_목록에_없는_번호는_열지_않는다() -> None:
    result = await _hop({"note": "N9", "at": "10:00"})

    assert result.failed


async def test_워크스페이스_밖_회의는_열지_않는다() -> None:
    ctx = _context()
    label = ctx.references.notes.label_of(OTHER_ID)

    result = await _hop({"note": label, "at": "10:00"}, ctx)

    assert result.failed


async def test_회의를_못_읽으면_턴을_잇고_못_읽었다고_알린다() -> None:
    result = await _hop({"at": "10:00"}, _context(note=None))

    assert result.failed


async def test_연_회의는_근거_줄에_선다() -> None:
    ctx = _context()

    await _hop({"at": "10:00"}, ctx)

    assert NOTE_ID in ctx.read_notes
