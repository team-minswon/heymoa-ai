"""범위가 힌트로 동작하는가.

**경계가 아닙니다.** 붙인 것은 **먼저 볼 곳**이고, 거기 없으면 워크스페이스 안에서 더 찾습니다.
못 넘는 선은 워크스페이스 하나입니다 — 그것은 범위가 아니라 **권한**입니다.

넓힌 것을 조용히 넓히지 않는 자리는 `message_end.refs` 하나이고, 그래서 새 프레임이 없습니다.
그 판단이 세 곳에 흩어져 있어서 여기서 한 번에 봅니다 — 회의 요약·전사 검색 도구와 근거 줄.
"""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain.tools import ToolRuntime

from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.tools.notes import (
    NOTE_UNAVAILABLE,
    UNKNOWN_NOTE,
    build_meeting_summary,
)
from heymoa.infrastructure.tools.transcripts import UNKNOWN_NOTES, build_transcripts_search
from tests.doubles.ports import Sources
from tests.factories.chat import context, turn
from tests.factories.notes import PROJECT_ID, brief, snapshot, workspace
from tests.factories.policies import RENDERING, tool_deps

IN_SCOPE = "0NOTEA0000001"
OUT_SCOPE = "0NOTEB0000002"
ELSEWHERE = "0NOTEC0000003"


def _retrieved(note_id: str) -> RetrievedHitDto:
    """`channels` 는 비면 `RetrievedHitDto` 이 거절합니다 — 어느 레인이 올렸는지 없기 때문입니다."""
    return RetrievedHitDto(
        hit=SearchHitVo(note_id=note_id, text="배포 얘기", start_ms=0),
        channels=frozenset({RetrievalChannel.VECTOR}),
    )


class _Search:
    """무엇을 경계로 받았는지 **순서대로** 남깁니다. 순서가 곧 「먼저 본 곳」입니다."""

    def __init__(self, hits: list[RetrievedHitDto] | None = None) -> None:
        self.scopes: list[NoteScopeVo] = []
        self._hits = hits or []

    async def replace_all(self, note_id: str, chunks: Any) -> None: ...

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        self.scopes.append(scope)
        allowed = set(scope.note_ids)
        return [found for found in self._hits if found.hit.note_id in allowed][:limit]

    async def find_indexed_notes(self, note_ids: Any) -> frozenset[str]:
        return frozenset(note_ids)


OTHER_PROJECT = "01JPROJECT002"


def _context(**turn_kwargs: object) -> AgentContext:
    """`OUT_SCOPE` 는 **다른 프로젝트**입니다. 같은 프로젝트에 두면 프로젝트 범위로
    좁혀도 둘 다 남아 「먼저 본다」가 검사에서 안 갈립니다."""
    sources = Sources(
        note=snapshot(OUT_SCOPE),
        notes=workspace(
            brief(IN_SCOPE),
            brief(OUT_SCOPE, project_id=OTHER_PROJECT, project_title="다른 것"),
        ),
    )
    return replace(context(), sources=sources, turn=turn(**turn_kwargs))  # type: ignore[arg-type]


def _runtime(ctx: AgentContext) -> ToolRuntime[AgentContext]:
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


async def _read(ctx: AgentContext, note_id: str) -> str:
    tool = build_meeting_summary(RENDERING)
    runtime = _runtime(ctx)
    # 모델은 번호로 부릅니다. 목록에 실렸을 때 받는 번호를 여기서 미리 줍니다.
    label = ctx.references.notes.label_of(note_id)
    # content_and_artifact 도구를 ToolCall 없이 부르면 content 문자열만 옵니다.
    return str(await tool.ainvoke({"note": label, "runtime": runtime}))


async def _search(ctx: AgentContext, search: _Search, notes: list[str] | None = None) -> str:
    deps = tool_deps(search=search)
    tool = build_transcripts_search(deps, RENDERING)
    runtime = _runtime(ctx)
    return str(await tool.ainvoke({"queries": ["배포"], "notes": notes, "runtime": runtime}))


async def test_범위_밖_회의록도_열린다() -> None:
    """★ **범위는 힌트입니다.** 모델이 범위 밖을 지목하면 엽니다 — 붙인 것은 먼저 볼 곳이지
    못 넘는 담장이 아닙니다."""
    ctx = _context(note_ids=(IN_SCOPE,))
    await _read(ctx, OUT_SCOPE)

    assert ctx.sources.asked == [f"summary:{OUT_SCOPE}"]  # type: ignore[attr-defined]


async def test_범위_밖을_열면_근거_줄에_선다() -> None:
    """★ **이것이 알림입니다.** 넓힌 것을 조용히 넓히면 사용자는 자기가 붙인 것만 봤다고
    믿습니다. 범위 밖 회의록이 `refs` 에 서는 것으로 압니다 — 새 프레임이 없는 이유입니다."""
    ctx = _context(note_ids=(IN_SCOPE,))

    await _read(ctx, OUT_SCOPE)

    assert OUT_SCOPE in ctx.read_notes


@pytest.mark.parametrize("in_scope", [False, True])
async def test_범위에_붙었는지와_무관하게_서버의_요약_권한_거절을_보존한다(in_scope: bool) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            403, json={"success": False, "data": None, "error": {"code": "AGENT_SCOPE_DENIED"}}
        )

    client = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(answer))
    ctx = replace(
        _context(note_ids=(IN_SCOPE, ELSEWHERE) if in_scope else (IN_SCOPE,)),
        sources=HttpContextSource(client, "token", None),
    )
    result = await _read(ctx, ELSEWHERE)

    assert (result, [request.url.path for request in seen], ctx.read_notes) == (
        NOTE_UNAVAILABLE,
        [f"/internal/v1/notes/{ELSEWHERE}/meeting-review/summary"],
        {},
    )


async def test_회의록_본문_실패는_도구_밖으로_전파하지_않습니다() -> None:
    sources = Sources(notes=workspace(brief(IN_SCOPE)))
    ctx = replace(_context(note_ids=(IN_SCOPE,)), sources=sources)

    result = await _read(ctx, IN_SCOPE)

    assert result == NOTE_UNAVAILABLE
    assert sources.asked == [f"summary:{IN_SCOPE}"]


async def test_범위에_남의_워크스페이스_노트를_붙여도_검색이_안_본다() -> None:
    """★ **못 넘는 선은 워크스페이스 하나입니다.**

    `noteIds` 는 요청 본문 값이라 무엇이든 들어올 수 있습니다. 범위 밖은 힌트라 넘어가도
    되지만 **워크스페이스 밖은 권한**이라 안 됩니다. 검색은 server 조회 전에 AI 색인을
    고르므로 검색의 **1차 패스**에서도 권한을 확인해야 합니다.

    그리고 `NoteScopeVo.workspace_id` 는 질의에 안 쓰입니다 —
    `transcript_units` 에 workspace 컬럼이 없어 `note_id in (...)` 하나로만 거릅니다.
    **그래서 여기서 안 거르면 아무도 안 거릅니다.**

    spec 의 완료 기준: 「범위가 붙은 턴의 `transcripts.search` 가 범위 밖 회의록도 결과에
    낼 수 있다. **워크스페이스 밖은 못 낸다**」
    """
    search = _Search()

    await _search(_context(note_ids=(IN_SCOPE, ELSEWHERE)), search)

    # 1차든 2차든, 어느 왕복에도 워크스페이스 밖 id 가 실리면 안 된다.
    for scope in search.scopes:
        assert ELSEWHERE not in scope.note_ids


async def test_붙인_범위를_먼저_본다() -> None:
    """★ **한 번에 다 던지면 거리순 상한이 전역이라** 범위 밖이 더 가깝다는 이유로
    붙인 회의록을 결과에서 통째로 밀어냅니다 — 지목한 A 를 아예 안 본 답이 나옵니다."""
    search = _Search()

    await _search(_context(note_ids=(IN_SCOPE,)), search)

    assert set(search.scopes[0].note_ids) == {IN_SCOPE}


async def test_모자라면_워크스페이스로_넓힌다() -> None:
    """★ **먼저 보는 것과 닫는 것은 다릅니다.** 범위 안에서 못 채우면 나머지 자리를
    워크스페이스가 채웁니다 — 안 그러면 「먼저」가 「만」이 됩니다."""
    search = _Search()

    await _search(_context(note_ids=(IN_SCOPE,)), search)

    assert set(search.scopes[-1].note_ids) == {IN_SCOPE, OUT_SCOPE}


async def test_범위_안에서_다_채우면_안_넓힌다() -> None:
    """넓힐 이유가 없을 때 왕복을 더 돌지 않습니다."""
    search = _Search([_retrieved(IN_SCOPE)] * RENDERING.search_hits)

    await _search(_context(note_ids=(IN_SCOPE,)), search)

    assert len(search.scopes) == 1


async def test_범위가_없으면_왕복이_하나다() -> None:
    """좁힐 것이 없으면 두 번 부를 이유가 없습니다."""
    search = _Search()

    await _search(_context(), search)

    assert len(search.scopes) == 1


async def test_프로젝트_범위도_먼저_본다() -> None:
    """프로젝트도 같은 규칙입니다 — 먼저 보되 담장은 아닙니다."""
    search = _Search()

    await _search(_context(project_ids=(PROJECT_ID,)), search)

    assert set(search.scopes[0].note_ids) == {IN_SCOPE}


async def test_검색_경계에_워크스페이스가_실린다() -> None:
    search = _Search()

    await _search(_context(note_ids=(IN_SCOPE,)), search)

    assert search.scopes[0].workspace_id == turn().workspace_id


async def test_범위_밖에서_찾은_회의록도_근거로_남는다() -> None:
    """★ **빠짐없이 서야 합니다.** 하나라도 빠지면 넓힌 사실이 그만큼 안 보입니다."""
    search = _Search([_retrieved(OUT_SCOPE)])
    ctx = _context(note_ids=(IN_SCOPE,))

    await _search(ctx, search)

    assert OUT_SCOPE in ctx.read_notes


async def test_목록에_없는_번호는_서버에_묻지_않고_거절한다() -> None:
    """번호표 밖의 번호는 모델의 실수입니다. 어디서 고를지를 알리고 끝냅니다."""
    ctx = _context(note_ids=(IN_SCOPE,))
    tool = build_meeting_summary(RENDERING)

    text = str(await tool.ainvoke({"note": "N9", "runtime": _runtime(ctx)}))

    assert text == UNKNOWN_NOTE and ctx.sources.asked == []  # type: ignore[attr-defined]


async def test_검색을_워크스페이스_밖_회의로_좁히면_거절한다() -> None:
    """`notes` 도 요청 범위처럼 워크스페이스 안이어야 합니다. 번호표에 남은 옛 회의일 수 있습니다."""
    ctx = _context(note_ids=(IN_SCOPE,))
    outside = ctx.references.notes.label_of(ELSEWHERE)
    search = _Search()

    assert (await _search(ctx, search, [outside]), search.scopes) == (UNKNOWN_NOTES, [])
