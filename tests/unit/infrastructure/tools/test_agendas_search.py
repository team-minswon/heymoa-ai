"""`agendas_search` 가 질의·색인·회의 번호의 실패를 실패로 알리고, 찾은 안건을 회의별로 싣는가."""

from dataclasses import replace

import pytest
from langchain.tools import ToolRuntime

from heymoa.application.interfaces.agendas import FoundAgendaDto
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.tools.agendas import (
    NO_QUERY,
    UNAVAILABLE,
    UNKNOWN_NOTES,
    build_agendas_search,
)
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import TITLE, brief, workspace
from tests.factories.policies import RENDERING, tool_deps

NOTE = "0NOTE00000001"
OTHER = "0NOTE00000002"


class _Index:
    def __init__(self, *found: FoundAgendaDto) -> None:
        self._found = list(found)
        self.asked: list[NoteScopeVo] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundAgendaDto]:
        self.asked.append(scope)
        return [each for each in self._found if each.note_id in scope.note_ids][:limit]


def _context() -> AgentContext:
    return replace(context(), sources=Sources(notes=workspace(brief(NOTE), brief(OTHER))))


async def _search(
    index: _Index | None, args: dict[str, object], ctx: AgentContext | None = None
) -> ToolResult:
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx or _context(),
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    tool = build_agendas_search(tool_deps(agendas=index), RENDERING)
    message = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "agendas_search",
            "args": {**args, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def test_빈_질의는_실패로_알린다() -> None:
    result = await _search(_Index(), {"queries": ["  "]})

    assert (result.failed, result.text) == (True, NO_QUERY)


async def test_색인이_없으면_다시_불러도_안_되는_실패다() -> None:
    result = await _search(None, {"queries": ["예산"]})

    assert (result.unavailable, result.text) == (True, UNAVAILABLE)


async def test_모르는_회의_번호는_실패로_알리고_찾지_않는다() -> None:
    index = _Index()

    result = await _search(index, {"queries": ["예산"], "notes": ["N99"]})

    assert (result.failed, result.text, index.asked) == (True, UNKNOWN_NOTES, [])


async def test_찾은_안건을_회의_머리_아래에_싣는다() -> None:
    result = await _search(_Index(FoundAgendaDto(NOTE, "A1", "예산 조정")), {"queries": ["예산"]})

    assert result.text == f"## [N1] {TITLE}\n- 예산 조정"


async def test_정상_검색_0건은_확인한_영건으로_돌려준다() -> None:
    result = await _search(_Index(), {"queries": ["예산"]})

    assert (result.failed, result.found) == (False, 0)


class _PartlyBroken(_Index):
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundAgendaDto]:
        if query == "장애":
            raise SearchUnavailableError("색인 실패")
        return await super().find_similar(scope, query, limit)


@pytest.mark.parametrize("found", [False, True])
async def test_부분_실패도_정상_안건_결과와_함께_알린다(found: bool) -> None:
    items = (FoundAgendaDto(NOTE, "A1", "예산 조정"),) if found else ()
    normal = await _search(_Index(*items), {"queries": ["예산"]})
    partial = await _search(_PartlyBroken(*items), {"queries": ["장애", "예산"]})

    assert (
        partial.failed,
        partial.text,
        partial.found,
        partial.notice != normal.notice,
    ) == (False, normal.text, normal.found, True)
