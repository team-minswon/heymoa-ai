"""회의 요약과 전사 검색이 무엇을 싣는가.

회의 요약은 전사를 싣지 않고, 발언은 운영 전사 색인으로 찾아 찾은 조각마다 후보 줄 하나를 싣습니다.
긴 회의의 번복(앞의 값과 뒤의 값)이 둘 다 실리고 시각이 붙어야 나중 값을 지금 기준으로 고릅니다.
"""

from collections.abc import Sequence
from dataclasses import replace

from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import MeetingStatus, NoteSnapshotDto, SpokenLineDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import ContextUnavailableError, SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.tools.notes import build_meeting_summary
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.tools.transcripts import build_transcripts_search
from heymoa.infrastructure.turn_context import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import DEFAULT_SUMMARY, TITLE, brief, workspace
from tests.factories.policies import PHRASES, RENDERING, tool_deps

NOTE_ID = "0NOTEA0000001"
FILLER = "다음 주 일정은 그대로 갑니다."
FIRST = "앱 스토어 제출은 11월 3일로 하겠습니다."
LATER = "아까 말한 11월 3일은 취소할게요. 제출은 11월 17일로 다시 잡겠습니다."
LINES = tuple(
    SpokenLineDto(text, start_ms=at * 30_000, speaker="서연")
    for at, text in enumerate([FILLER] * 20 + [FIRST] + [FILLER] * 300 + [LATER] + [FILLER] * 5)
)
MEETING = NoteSnapshotDto(NOTE_ID, "출시 회의", MeetingStatus.ENDED, LINES, DEFAULT_SUMMARY)


def _hit(text: str) -> RetrievedHitDto:
    line = next(each for each in LINES if each.text == text)
    return RetrievedHitDto(
        SearchHitVo(NOTE_ID, text, line.start_ms), frozenset({RetrievalChannel.TRIGRAM})
    )


class _Search:
    """질의마다 정해 둔 조각을 돌려줍니다. 색인된 회의는 `indexed` 입니다."""

    def __init__(self, by_query: dict[str, list[RetrievedHitDto]], indexed: bool = True) -> None:
        self._by_query = by_query
        self._indexed = indexed
        self.scopes: list[NoteScopeVo] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.scopes.append(scope)
        return self._by_query.get(query, [])[:limit]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        return frozenset(note_ids) if self._indexed else frozenset()


def _context() -> AgentContext:
    return replace(context(), sources=Sources(note=MEETING, notes=workspace(brief(NOTE_ID))))


def _runtime(ctx: AgentContext) -> ToolRuntime[AgentContext]:
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


async def _call(tool: object, ctx: AgentContext, name: str, args: dict[str, object]) -> ToolResult:
    message = await tool.ainvoke(  # type: ignore[attr-defined]
        {"type": "tool_call", "id": "c1", "name": name, "args": {**args, "runtime": _runtime(ctx)}}
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def _summary() -> ToolResult:
    ctx = _context()
    label = ctx.references.notes.label_of(NOTE_ID)
    return await _call(
        build_meeting_summary(RENDERING, PHRASES), ctx, "meeting_summary", {"note": label}
    )


async def _search(
    search: _Search, queries: list[str], *, narrowed: bool = True
) -> tuple[ToolResult, AgentContext]:
    ctx = _context()
    args: dict[str, object] = {"queries": queries}
    if narrowed:
        args["notes"] = [ctx.references.notes.label_of(NOTE_ID)]
    tool = build_transcripts_search(tool_deps(search=search), RENDERING)
    return await _call(tool, ctx, "transcripts_search", args), ctx


async def test_회의_요약은_전사를_싣지_않는다() -> None:
    assert FIRST not in (await _summary()).text


async def test_회의_요약은_분석_세_절을_싣는다() -> None:
    assert "## 결정사항" in (await _summary()).text


async def test_회의_요약은_발언을_전사_검색으로_찾으라고_안내한다() -> None:
    assert "transcripts_search" in (await _summary()).notice


async def test_질의_여럿의_결과를_합쳐_번복_둘을_다_싣는다() -> None:
    """질의 하나가 앞의 값만, 다른 하나가 뒤의 값만 찾아도 한 결과에 둘 다 있어야 지금 값을 고릅니다."""
    search = _Search({"제출일": [_hit(FIRST)], "제출 다시": [_hit(LATER)]})

    result, _ = await _search(search, ["제출일", "제출 다시"])

    assert (FIRST in result.text, LATER in result.text) == (True, True)


async def test_찾은_줄은_관련도_순서다() -> None:
    """시각은 줄마다 붙으니 번복은 시각으로 가립니다. 관련도가 높은 줄이 상한 앞에 섭니다."""
    search = _Search({"제출": [_hit(LATER), _hit(FIRST)]})

    result, _ = await _search(search, ["제출"])

    assert result.text.index(LATER) < result.text.index(FIRST)


async def test_찾은_줄에_회의_번호와_시각과_화자를_붙인다() -> None:
    search = _Search({"제출": [_hit(FIRST)]})

    result, _ = await _search(search, ["제출"])

    assert f"[N1 10:00] 서연: {FIRST}" in result.text


async def test_찾은_줄의_앞뒤_발언은_싣지_않는다() -> None:
    """앞뒤를 실으면 대목 하나가 커져 상한에 몇 개밖에 안 실리고, 정답 줄이 밀려납니다."""
    result, _ = await _search(_Search({"제출": [_hit(FIRST)]}), ["제출"])

    assert FILLER not in result.text


async def test_회의_머리에_번호와_제목을_단다() -> None:
    result, _ = await _search(_Search({"제출": [_hit(FIRST)]}), ["제출"])

    assert result.text.startswith(f"### [N1] {TITLE} (2026-07-22)")


async def test_찾은_회의는_근거_줄에_선다() -> None:
    _, ctx = await _search(_Search({"제출": [_hit(FIRST)]}), ["제출"])

    assert NOTE_ID in ctx.read_notes


async def test_좁힌_회의_안에서만_찾는다() -> None:
    search = _Search({"제출": [_hit(FIRST)]})

    await _search(search, ["제출"])

    assert [scope.note_ids for scope in search.scopes] == [(NOTE_ID,)]


async def test_색인이_없는_회의는_없다고_하지_않고_색인이_없다고_알린다() -> None:
    """검색 0건을 「그런 말이 없었다」로 읽으면 색인 전 회의에서 거짓 부재가 됩니다."""
    result, _ = await _search(_Search({}, indexed=False), ["제출"])

    assert "색인이 아직 없어" in result.notice


async def test_색인된_회의에서_못_찾으면_못_찾았다고_알린다() -> None:
    result, _ = await _search(_Search({}), ["제출"])

    assert (result.found, "색인" in result.notice) == (0, False)


async def test_글자_상한을_넘는_줄은_일부라고_알린다() -> None:
    """잘린 것을 전부로 믿지 않게, 싣지 못한 줄이 있으면 그 수를 밝힙니다."""
    ctx = _context()
    narrow = RENDERING.model_copy(update={"tool_result_chars": len("서연" + FIRST)})
    tool = build_transcripts_search(
        tool_deps(search=_Search({"제출": [_hit(FIRST), _hit(LATER)]})), narrow
    )

    result = await _call(tool, ctx, "transcripts_search", {"queries": ["제출"]})

    assert PHRASES[transcripts.LINES_OMITTED].format(count=1) in result.notice


async def test_질의가_비면_찾지_않고_다시_부르라고_한다() -> None:
    search = _Search({})

    result, _ = await _search(search, ["  "])

    assert (result.failed, search.scopes) == (True, [])


class _PartlyBroken(_Search):
    """정해 둔 질의 하나만 색인이 답하지 않습니다."""

    def __init__(self, by_query: dict[str, list[RetrievedHitDto]], broken: str) -> None:
        super().__init__(by_query)
        self._broken = broken

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        if query == self._broken:
            raise SearchUnavailableError("색인이 답하지 않습니다")
        return await super().find_similar(scope, query, limit)


async def test_질의_하나가_0건이어도_다른_질의의_결과를_싣는다() -> None:
    result, _ = await _search(_Search({"제출일": [_hit(FIRST)]}), ["없는 말", "제출일"])

    assert FIRST in result.text


async def test_질의_하나가_실패해도_다른_질의의_결과를_싣는다() -> None:
    """질의 여럿은 같은 것을 다른 표현으로 찾는 것이라, 하나가 실패해도 나머지로 답할 수 있습니다."""
    search = _PartlyBroken({"제출일": [_hit(FIRST)]}, broken="앱 심사 마감")

    result, _ = await _search(search, ["앱 심사 마감", "제출일"])

    assert FIRST in result.text


async def test_일부_질의_실패는_정상_0건과_구분해_알린다() -> None:
    queries = ["앱 심사 마감", "제출일"]
    normal, _ = await _search(_Search({}), queries)
    partial, _ = await _search(_PartlyBroken({}, broken="앱 심사 마감"), queries)

    assert (
        partial.failed,
        partial.found,
        "일부 검색 질의가 실패했습니다" in partial.notice,
        partial.notice != normal.notice,
    ) == (False, 0, True, True)


async def test_일부_질의에서_찾은_근거와_실패_안내를_함께_싣는다() -> None:
    search = _PartlyBroken({"제출일": [_hit(FIRST)]}, broken="앱 심사 마감")
    result, _ = await _search(search, ["앱 심사 마감", "제출일"])

    assert (
        result.failed,
        result.found,
        FIRST in result.text,
        "일부 검색 질의가 실패했습니다" in result.notice,
    ) == (False, 1, True, True)


async def test_원문_읽기_실패는_색인_발견과_함께_알린다() -> None:
    ctx = replace(_context(), sources=Sources(notes=workspace(brief(NOTE_ID))))
    label = ctx.references.notes.label_of(NOTE_ID)
    tool = build_transcripts_search(tool_deps(search=_Search({"제출일": [_hit(FIRST)]})), RENDERING)
    result = await _call(tool, ctx, "transcripts_search", {"queries": ["제출일"], "notes": [label]})

    assert (
        result.failed,
        result.found,
        FIRST in result.text,
        "N1 회의는 색인으로 찾았지만" in result.notice,
        "현재 원문과 화자는 확인하지 못했습니다" in result.notice,
    ) == (False, 1, True, True, True)


async def test_정상_원문을_읽었으면_거짓_실패를_알리지_않는다() -> None:
    result, _ = await _search(_Search({"제출일": [_hit(FIRST)]}), ["제출일"])

    assert "회의는 색인으로 찾았지만" not in result.notice


async def test_원문_실패와_질의_실패_안내를_함께_보존한다() -> None:
    ctx = replace(_context(), sources=Sources(notes=workspace(brief(NOTE_ID))))
    label = ctx.references.notes.label_of(NOTE_ID)
    search = _PartlyBroken({"제출일": [_hit(FIRST)]}, broken="앱 심사 마감")
    tool = build_transcripts_search(tool_deps(search=search), RENDERING)
    result = await _call(
        tool, ctx, "transcripts_search", {"queries": ["앱 심사 마감", "제출일"], "notes": [label]}
    )

    assert (
        FIRST in result.text,
        "앱 심사 마감" in result.notice,
        "N1 회의는 색인으로 찾았지만" in result.notice,
    ) == (True, True, True)


async def test_한_회의의_원문_실패는_다른_회의의_화자와_본문을_버리지_않는다() -> None:
    other = "0NOTEB0000002"

    class OneUnreadable(Sources):
        async def note(self, note_id: str) -> NoteSnapshotDto:
            if note_id == other:
                raise ContextUnavailableError("원문을 읽지 못했습니다")
            return await super().note(note_id)

    sources = OneUnreadable(note=MEETING, notes=workspace(brief(NOTE_ID), brief(other)))
    ctx = replace(_context(), sources=sources)
    labels = [ctx.references.notes.label_of(note_id) for note_id in (NOTE_ID, other)]
    other_hit = RetrievedHitDto(
        SearchHitVo(other, "검수는 금요일입니다", 0), frozenset({RetrievalChannel.TRIGRAM})
    )
    tool = build_transcripts_search(
        tool_deps(search=_Search({"제출일": [_hit(FIRST), other_hit]})), RENDERING
    )
    result = await _call(tool, ctx, "transcripts_search", {"queries": ["제출일"], "notes": labels})

    assert (
        f"서연: {FIRST}" in result.text,
        "검수는 금요일입니다" in result.text,
        "N2 회의는 색인으로 찾았지만" in result.notice,
        "N1 회의는 색인으로 찾았지만" in result.notice,
    ) == (True, True, True, False)
