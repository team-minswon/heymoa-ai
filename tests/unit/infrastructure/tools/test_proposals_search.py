"""명제 색인이 찾은 판만 원본 후보 API에서 읽는지 확인합니다."""

from dataclasses import replace

import httpx
import pytest
from langchain.tools import ToolRuntime

from heymoa.application.dto.notes import NoteProposalsDto, ProposalRevisionDto
from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import ProposalHandle
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.proposals import (
    SEARCH_UNAVAILABLE,
    build_proposals_search,
)
from heymoa.infrastructure.tools.result import ToolResult
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import TITLE, brief, workspace
from tests.factories.policies import RENDERING, tool_deps

NOTE = "0N0TE00000001"
OTHER = "0N0TE00000002"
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


def _context() -> AgentContext:
    sources = Sources(
        notes=workspace(brief(NOTE), brief(OTHER)),
        proposals={NOTE: FEED},
    )
    return replace(context(), sources=sources)


async def _search(
    index: _Index | None,
    args: dict[str, object],
    ctx: AgentContext | None = None,
    *,
    status: int = 200,
    transport: httpx.AsyncBaseTransport | None = None,
    limits: RenderingLimits = RENDERING,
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

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/internal/v2/notes/{NOTE}/query/proposal-candidates"
        if status != 200:
            return httpx.Response(status, json={"success": False, "data": None, "error": None})
        ids = request.url.params["candidateIds"].split(",")
        revisions = request.url.params["candidateRevisions"].split(",")
        selected = []
        for proposal_id, revision in zip(ids, revisions, strict=True):
            proposal = FEED.find(proposal_id)
            if proposal is None or proposal.latest.revision != int(revision):
                continue
            latest = proposal.latest
            selected.append(
                {
                    "proposalId": proposal_id,
                    "revision": latest.revision,
                    "kind": latest.kind,
                    "status": latest.status,
                    "closeReason": latest.close_reason,
                    "content": latest.content,
                    "createdSequence": 1,
                }
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "proposals": selected,
                    "nextCandidateIndex": None,
                    "examinedThroughCandidateIndex": len(ids),
                    "batchExhausted": True,
                },
                "error": None,
            },
        )

    async with httpx.AsyncClient(
        base_url="http://server", transport=transport or httpx.MockTransport(handle)
    ) as client:
        tool = build_proposals_search(
            tool_deps(proposals=index, heymoa=AgentApi(client, "token", None)), limits
        )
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


async def test_찾은_명제를_원본의_현재_판으로_싣는다() -> None:
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL, 2)), {"queries": ["민수 할 일"]})

    assert "금요일까지" in result.text


async def test_읽은_판을_표시하고_안_읽은_이력의_변경_횟수를_만들지_않는다() -> None:
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL, 2)), {"queries": ["민수 할 일"]})

    assert ("2판" in result.text, "번 바뀜" in result.text) == (True, False)


async def test_찾은_명제에_이어_열_번호를_매긴다() -> None:
    ctx = _context()

    await _search(_Index(FoundProposalDto(NOTE, PROPOSAL, 2)), {"queries": ["민수"]}, ctx)

    assert ctx.references.proposals.item_at("D1") == ProposalHandle(NOTE, PROPOSAL)


async def test_회의_머리에_번호와_제목을_단다() -> None:
    result = await _search(_Index(FoundProposalDto(NOTE, PROPOSAL, 2)), {"queries": ["민수"]})

    assert result.text.startswith(f"## [N1] {TITLE}")


async def test_원본_조건에_맞지_않는_후보는_싣지_않고_밝힌다() -> None:
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 2), FoundProposalDto(NOTE, GONE, 1)),
        {"queries": ["민수"]},
    )

    assert (result.found, "후보 1개는 현재 원본 조건" in result.notice) == (1, True)


async def test_모든_원본_후보를_못_읽으면_빈_성공으로_반환하지_않는다() -> None:
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 2)),
        {"queries": ["민수"]},
        status=503,
    )

    assert (result.failed, result.found, "원본 후보는 읽지 못해" in result.text) == (
        True,
        None,
        True,
    )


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
    items = (FoundProposalDto(NOTE, PROPOSAL, 2),) if found else ()
    normal = await _search(_Index(*items), {"queries": ["민수"]})
    partial = await _search(_PartlyBroken(*items), {"queries": ["장애", "민수"]})

    assert (
        partial.failed,
        partial.text,
        partial.found,
        partial.notice != normal.notice,
    ) == (False, normal.text, normal.found, True)
