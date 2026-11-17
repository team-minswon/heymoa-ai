"""후보의 검사 범위·부분 실패와 발견 번호의 후속 읽기를 확인합니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.application.dto.notes import NoteProposalsDto
from heymoa.application.interfaces.search.proposal_search import FoundProposalDto
from heymoa.application.services.chat.chat_references import ProposalHandle
from heymoa.infrastructure.agent.chatbot.graph_state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.turn_context import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.factories.policies import RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_proposal_candidate_reads import _NoFeed, _page, _row
from tests.unit.infrastructure.tools.test_proposals import _open
from tests.unit.infrastructure.tools.test_proposals_search import (
    FEED,
    GONE,
    NOTE,
    OTHER,
    PROPOSAL,
    _Index,
    _search,
)


@pytest.mark.parametrize(
    "wrong",
    [
        {"examinedThroughCandidateIndex": 0},
        {"batchExhausted": False, "nextCandidateIndex": 9, "examinedThroughCandidateIndex": 9},
        {"batchExhausted": False, "nextCandidateIndex": 1, "examinedThroughCandidateIndex": 0},
        {"proposals": [{}]},
        {"batchExhausted": "true"},
    ],
)
async def test_손상된_후보_응답을_정상_부재나_검사완료로_바꾸지_않는다(
    wrong: dict[str, Any],
) -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = _page([], 1).json()["data"] | wrong
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 2)),
        {"queries": ["결정"]},
        transport=httpx.MockTransport(respond),
    )
    assert (len(seen), result.failed, result.found) == (1, True, None)


@pytest.mark.parametrize("malformed", [False, True])
async def test_첫_회의_실패_뒤에도_다음_회의를_읽고_실패를_함께_알린다(malformed: bool) -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if f"/notes/{NOTE}/" in request.url.path:
            return (
                httpx.Response(200, json={"success": True, "data": [], "error": None})
                if malformed
                else httpx.Response(403, json={"success": False, "error": None})
            )
        return _page([_row(GONE, "두 번째 회의 결정")], 1)

    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE), brief(OTHER))))
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 2), FoundProposalDto(OTHER, GONE, 2)),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(respond),
    )
    assert (
        seen,
        result.failed,
        result.found,
        "두 번째 회의 결정" in result.text,
        bool(result.notice),
        ctx.references.proposals.item_at("D1"),
    ) == (
        [
            f"/internal/v2/notes/{NOTE}/query/proposal-candidates",
            f"/internal/v2/notes/{OTHER}/query/proposal-candidates",
        ],
        False,
        1,
        True,
        True,
        ProposalHandle(OTHER, GONE),
    )


async def test_부분_후보_페이지를_자동_소진하지_않고_확인한_판만_남긴다() -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = _page([_row(PROPOSAL)], 2).json()["data"] | {
            "batchExhausted": False,
            "nextCandidateIndex": 1,
        }
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    candidates = (FoundProposalDto(NOTE, PROPOSAL, 2), FoundProposalDto(NOTE, GONE, 2))
    partial = await _search(
        _Index(*candidates), {"queries": ["결정"]}, transport=httpx.MockTransport(respond)
    )
    complete = await _search(
        _Index(*candidates),
        {"queries": ["결정"]},
        transport=httpx.MockTransport(lambda _r: _page([_row(PROPOSAL)], 2)),
    )
    assert (len(seen), partial.failed, partial.found, partial.notice != complete.notice) == (
        1,
        False,
        1,
        True,
    )


async def test_오래된_색인_판이_탈락하면_현재_판으로_몰래_대체하지_않는다() -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _page([], 1)

    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE))))
    result = await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 1)),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(respond),
    )
    assert (
        len(seen),
        seen[0].url.params["candidateRevisions"],
        result.failed,
        result.found,
        ctx.references.proposals.item_at("D1"),
    ) == (1, "1", False, 0, None)


async def test_색인_영건이면_후보_HTTP와_변경_피드를_읽지_않는다() -> None:
    def respond(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("색인 영건인데 원본 후보를 읽었습니다")

    ctx = replace(context(), sources=_NoFeed(notes=workspace(brief(NOTE))))
    result = await _search(
        _Index(), {"queries": ["결정"]}, ctx, transport=httpx.MockTransport(respond)
    )
    assert (result.failed, result.found) == (False, 0)


class _History(Sources):
    def __init__(self) -> None:
        super().__init__(notes=workspace(brief(NOTE)), proposals={NOTE: FEED})
        self.feed_reads: list[str] = []

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        self.feed_reads.append(note_id)
        return await super().read_proposals(note_id)


async def test_검색_발견번호는_같은_원본_직접_읽기와_명시한_이력_읽기로_이어진다() -> None:
    sources = _History()
    ctx = replace(context(), sources=sources)
    seen = []
    proposal = FEED.find(PROPOSAL)
    assert proposal is not None
    row = _row(PROPOSAL, proposal.latest.content)
    row["kind"] = proposal.latest.kind

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/proposal-candidates"):
            return _page([row], 1)
        return httpx.Response(
            200,
            json={
                "success": True,
                "error": None,
                "data": {
                    "proposal": row,
                    "citations": [],
                    "agendas": [],
                    "hasMoreEvidence": False,
                    "nextCitationId": None,
                    "hasMoreAgendas": False,
                    "nextAgendaId": None,
                },
            },
        )

    await _search(
        _Index(FoundProposalDto(NOTE, PROPOSAL, 2)),
        {"queries": ["결정"]},
        ctx,
        transport=httpx.MockTransport(respond),
    )
    after_search = list(sources.feed_reads)
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        api = AgentApi(client, None)
        tools = [
            spec.build(tool_deps(heymoa=api))
            for spec in tool_specs(RENDERING)
            if spec.model_name == "workspace_note_proposal"
        ]
        graph = StateGraph(ProviderState, context_schema=AgentContext)
        graph.add_node("read", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
        graph.add_edge(START, "read")
        out = await graph.compile().ainvoke(
            {
                PROVIDER_MESSAGES: [
                    AIMessage(
                        "",
                        tool_calls=[
                            {
                                "name": "workspace_note_proposal",
                                "id": "direct",
                                "args": {"note": "N1", "proposal": "D1", "revision": 2},
                            }
                        ],
                    )
                ]
            },
            context=ctx,
        )
    after_direct = list(sources.feed_reads)
    history = await _open(ctx, "D1")
    assert (
        after_search,
        after_direct,
        sources.feed_reads,
        seen[-1].url.path,
        seen[-1].url.params["revision"],
        out[PROVIDER_MESSAGES][-1].status,
        history.failed,
        "1판" in history.text,
        "2판" in history.text,
    ) == (
        [],
        [],
        [NOTE],
        f"/internal/v2/notes/{NOTE}/query/proposals/{PROPOSAL}",
        "2",
        "success",
        False,
        True,
        True,
    )
