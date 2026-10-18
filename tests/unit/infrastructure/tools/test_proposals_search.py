"""`proposals_search` 가 명제 색인으로 찾고 server 피드의 최신 판으로 싣는가."""

from dataclasses import replace

import pytest
from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import NoteProposalsDto, ProposalRevisionDto
from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.application.services.chat.chat_references import ProposalHandle
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.proposals import (
    SEARCH_UNAVAILABLE,
    build_proposals_search,
)
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import TITLE, brief, workspace
from tests.factories.policies import RENDERING, tool_deps

NOTE = "0NOTE00000001"
OTHER = "0NOTE00000002"
PROPOSAL = "0K9GVJT2C4Q2A"
GONE = "0K9GVJT2C4Q2B"
FEED = NoteProposalsDto.from_revisions(
    NOTE,
    [
        (
            PROPOSAL,
            ProposalRevisionDto(
                1,
                ProposalKind.ACTION_ITEM,
                ProposalStatus.OPEN,
                None,
                "민수: 배포 스크립트 고치기",
                (),
            ),
        ),
        (
            PROPOSAL,
            ProposalRevisionDto(
                2,
                ProposalKind.ACTION_ITEM,
                ProposalStatus.OPEN,
                None,
                "민수: 배포 스크립트 금요일까지",
                (),
            ),
        ),
    ],
)


class _Index:
    def __init__(self, *found: FoundProposalDto) -> None:
        self._found = list(found)
        self.asked: list[tuple[NoteScopeVo, str]] = []

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        self.asked.append((scope, query))
        return [each for each in self._found if each.note_id in scope.note_ids][:limit]


def _context(unreadable: tuple[str, ...] = ()) -> AgentContext:
    sources = Sources(
        notes=workspace(brief(NOTE), brief(OTHER)),
        proposals={NOTE: FEED},
        unreadable=unreadable,
    )
    return replace(context(), sources=sources)


async def _search(
    index: _Index | None, args: dict[str, object], ctx: AgentContext | None = None
) -> ToolResult:
    ctx = ctx or _context()
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    tool = build_proposals_search(tool_deps(proposals=index), RENDERING)
    message = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "c1",
            "name": "proposals_search",
            "args": {**args, "runtime": runtime},
        }
    )
    result = ToolResult.from_artifact(message.artifact)
    assert result is not None
    return result


async def test_찾은_명제를_피드의_최신_판으로_싣는다() -> None:
    """색인의 내용은 사본입니다. 지금 기준은 피드의 마지막 판입니다."""
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL)), {"queries": ["민수 할 일"]})

    assert "금요일까지" in result.text


async def test_번복된_명제는_바뀐_횟수를_밝힌다() -> None:
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL)), {"queries": ["민수 할 일"]})

    assert "1번 바뀜" in result.text


async def test_찾은_명제에_이어_열_번호를_매긴다() -> None:
    ctx = _context()

    await _search(_Index(FoundProposalDto(NOTE, PROPOSAL)), {"queries": ["민수"]}, ctx)

    assert ctx.references.proposals.item_at("D1") == ProposalHandle(NOTE, PROPOSAL)


async def test_회의_머리에_번호와_제목을_단다() -> None:
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL)), {"queries": ["민수"]})

    assert result.text.startswith(f"## [N1] {TITLE}")


async def test_피드에서_사라진_명제는_싣지_않고_밝힌다() -> None:
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL), FoundProposalDto(NOTE, GONE)),
        {"queries": ["민수"]},
    )

    assert (result.found, "1개는 색인에만" in result.notice) == (1, True)


async def test_피드를_못_읽은_회의는_밝힌다() -> None:
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL)),
        {"queries": ["민수"]},
        _context(unreadable=(NOTE,)),
    )

    assert "지금 읽지 못해" in result.notice


async def test_회의를_좁히면_그_회의_안에서만_찾는다() -> None:
    index = _Index()
    ctx = _context()
    label = ctx.references.notes.label_of(OTHER)

    await _search(index, {"queries": ["민수"], "notes": [label]}, ctx)

    assert [scope.note_ids for scope, _ in index.asked] == [(OTHER,)]


async def test_질의마다_찾는다() -> None:
    index = _Index()

    await _search(index, {"queries": ["민수 할 일", "민수 담당"]})

    assert [query for _, query in index.asked] == ["민수 할 일", "민수 담당"]


async def test_정상_검색_0건은_확인한_영건으로_돌려준다() -> None:
    result = await _search(_Index(), {"queries": ["민수"]})

    assert (result.failed, result.found) == (False, 0)


async def test_색인이_없으면_쓸_수_없다고_답한다() -> None:
    assert (await _search(None, {"queries": ["민수"]})).text == SEARCH_UNAVAILABLE


class _PartlyBroken(_Index):
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        if query == "장애":
            raise SearchUnavailableError("색인 실패")
        return await super().find_similar(scope, query, limit)


@pytest.mark.parametrize("found", [False, True])
async def test_부분_실패도_정상_명제_결과와_함께_알린다(found: bool) -> None:
    items = (FoundProposalDto(NOTE, PROPOSAL),) if found else ()
    normal = await _search(_Index(*items), {"queries": ["민수"]})
    partial = await _search(_PartlyBroken(*items), {"queries": ["장애", "민수"]})

    assert (
        partial.failed,
        partial.text,
        partial.found,
        partial.notice != normal.notice,
    ) == (False, normal.text, normal.found, True)
