"""그래프의 부분 상태·소속·이력·취소를 HTTP 경계에서 확인합니다."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.chat.chat_references import KnowledgeHandle, ProposalHandle
from heymoa.infrastructure.agent.chatbot.graph_state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context
from tests.factories.policies import RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_graph_query_reads import ITEM, OTHER, _page
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT, _read


def _args(domain: str) -> dict[str, Any]:
    return (
        {"project": "P1", "items": ["K1"], "hops": 3}
        if domain == "knowledge"
        else {"note": "N1", "proposals": ["D1"], "hops": 3}
    )


def _high_degree_page(domain: str) -> tuple[dict[str, Any], dict[str, Any]]:
    # frontier 20 + 새 노드 100은 server 기본 노드 300·관계 100 한도 안입니다.
    approved = domain == "knowledge"
    ids = [f"{number:013d}" for number in range(1, 121)]
    id_key = "itemIds" if approved else "proposalIds"
    ref_key = "itemId" if approved else "proposalId"
    position_key = "afterRelationId" if approved else "afterSequence"
    references = [
        {**({"type": "APPROVED"} if approved else {}), ref_key: identifier, "revision": 1}
        for identifier in ids
    ]
    continuations = [
        {
            id_key: ids[:20],
            position_key: "0000000000500" if approved else 500,
            "remainingHops": 3,
            "hopOffset": 0,
        },
        *[
            {
                id_key: ids[index : index + 20],
                position_key: None if approved else 0,
                "remainingHops": 2,
                "hopOffset": 1,
            }
            for index in range(20, 120, 20)
        ],
    ]
    page = {
        **({"approvalVersion": 4} if approved else {}),
        "relations": [
            {
                "id" if approved else "sequence": f"{401 + index:013d}"
                if approved
                else 401 + index,
                "hop": 1,
                "source": references[index % 20],
                "target": references[20 + index],
                "kind": "CAUSES",
                "label": "원인",
                "definitionVersion": 1,
                "reason": "저장된 이유",
                "conditions": None,
                "current": True,
            }
            for index in range(100)
        ],
        "items" if approved else "proposals": [
            {
                **({"reference": reference, "current": True} if approved else reference),
                "kind": "DECISION",
                "content": "저장된 항목",
                **(
                    {}
                    if approved
                    else {"status": "OPEN", "closeReason": None, "createdSequence": 1}
                ),
            }
            for reference in references
        ],
        "matchedItemIds" if approved else "matchedProposalIds": ids,
        "reachedDepth": 1,
        "relationQueries": 1,
        "truncated": True,
        "stopReason": "LIMIT",
        "continuations": continuations,
    }
    args = {
        "project" if approved else "note": "P1" if approved else "N1",
        "items" if approved else "proposals": ids[:20],
        **({"approval_version": 4} if approved else {}),
        "hops": 3,
        "limit": 100,
        "target_kind": "DECISION",
        "stop_on_target": False,
    }
    return args, page


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_고차수의_제어정보가_잘릴_때_부분_성공으로_모델에_전달하지_않는다(
    domain: str,
) -> None:
    args, page = _high_degree_page(domain)
    seen, result = await _read(f"workspace_{domain}_relations", args, page)
    message = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text,
            artifact=result,
            name=f"workspace_{domain}_relations",
            tool_call_id="g1",
        ),
    )

    assert (len(seen), result.failed, result.found, message.status) == (1, True, None, "error")


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
@pytest.mark.parametrize("partial", [True, False])
async def test_부분_여부와_이어읽기_분기가_모순되면_완료나_정상부분으로_반환하지_않는다(
    domain: str,
    partial: bool,
) -> None:
    page = _page(domain) | {"truncated": partial}
    if partial:
        page["continuations"] = []
    seen, result = await _read(f"workspace_{domain}_relations", _args(domain), page)

    assert (len(seen), result.failed) == (1, True)


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
@pytest.mark.parametrize(
    "wrong",
    [
        {"relationQueries": True},
        {"reachedDepth": -1},
        {"stopReason": "UNKNOWN"},
    ],
)
async def test_손상된_종료_metadata는_정상_그래프로_숨기지_않는다(
    domain: str, wrong: dict[str, Any]
) -> None:
    seen, result = await _read(
        f"workspace_{domain}_relations", _args(domain), _page(domain) | wrong
    )

    assert (len(seen), result.failed) == (1, True)


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_루트가_목표면_관계_0건_depth0도_일치를_보존한다(domain: str) -> None:
    page = _page(domain) | {
        "relations": [],
        "reachedDepth": 0,
        "relationQueries": 0,
        "stopReason": "TARGET_FOUND",
        "truncated": False,
        "continuations": [],
    }
    args = _args(domain) | {
        "target_items" if domain == "knowledge" else "target_proposals": [
            "K1" if domain == "knowledge" else "D1"
        ]
    }
    _, result = await _read(f"workspace_{domain}_relations", args, page)
    raw = json.loads(result.text)

    assert (
        result.failed,
        result.found,
        raw["reachedDepth"],
        raw["relationQueries"],
        raw["matchedItemIds" if domain == "knowledge" else "matchedProposalIds"],
    ) == (
        False,
        0,
        0,
        0,
        [ITEM],
    )


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_빈_검사창도_모든_다음_분기를_반환하고_자동_조회하지_않는다(domain: str) -> None:
    page = _page(domain) | {"relations": []}
    seen, result = await _read(f"workspace_{domain}_relations", _args(domain), page)

    assert (len(seen), result.failed, result.found, json.loads(result.text)["continuations"]) == (
        1,
        False,
        0,
        page["continuations"],
    )


async def test_원본_이력의_여러_revision을_같은_D번호에서_덮어쓰지_않는다() -> None:
    proposals = [
        {"proposalId": ITEM, "revision": 1, "content": "처음 결정"},
        {"proposalId": ITEM, "revision": 3, "content": "번복된 결정"},
    ]
    page = _page("proposal") | {"proposals": proposals}
    _, result = await _read(
        "workspace_proposal_relations", _args("proposal") | {"current_only": False}, page
    )
    raw = json.loads(result.text)

    assert (raw["references"]["D1"], raw["proposals"], raw["relations"]) == (
        {"proposalId": ITEM, "revisions": [1, 3]},
        proposals,
        page["relations"],
    )


async def _execute(
    domain: str, args: dict[str, Any], ctx: AgentContext, handler: Any
) -> ToolResult:
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        api = AgentApi(client, None)
        name = f"workspace_{domain}_relations"
        tools = [
            s.build(tool_deps(heymoa=api)) for s in tool_specs(RENDERING) if s.model_name == name
        ]
        builder = StateGraph(ProviderState, context_schema=AgentContext)
        builder.add_node("tools", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
        builder.add_edge(START, "tools")
        out = await builder.compile().ainvoke(
            {
                PROVIDER_MESSAGES: [
                    AIMessage("", tool_calls=[{"name": name, "id": "g1", "args": args}])
                ]
            },
            context=ctx,
        )
        result = ToolResult.from_artifact(out[PROVIDER_MESSAGES][-1].artifact)
        assert result is not None
        return result


@pytest.mark.parametrize("where", ["roots", "target"])
@pytest.mark.parametrize("different", ["project", "version", "note"])
async def test_출발이나_목표의_K_D_소속과_승인판을_섞으면_HTTP를_조회하지_않는다(
    where: str,
    different: str,
) -> None:
    domain = "proposal" if different == "note" else "knowledge"
    ctx = context()
    ctx.references.projects.label_of(PROJECT)
    ctx.references.notes.label_of(NOTE)
    ctx.references.proposals.label_of(ProposalHandle(NOTE, ITEM))
    ctx.references.proposals.label_of(ProposalHandle("0N0TE00000002", OTHER))
    for project, version, identifier in [
        (PROJECT, 4, ITEM),
        (
            "0PR0JECT00002" if different == "project" else PROJECT,
            5 if different == "version" else 4,
            OTHER,
        ),
    ]:
        ctx.references.items.label_of(
            KnowledgeHandle(project, version, ApprovedReferenceDto(parse_tsid(identifier), 3))
        )
    args = _args(domain)
    args["proposals" if domain == "proposal" else "items"] = [
        "D1" if domain == "proposal" else "K1"
    ]
    other = "D2" if domain == "proposal" else "K2"
    if where == "roots":
        args["proposals" if domain == "proposal" else "items"].append(other)
    else:
        args["target_proposals" if domain == "proposal" else "target_items"] = [other]
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": _page(domain), "error": None})

    result = await _execute(domain, args, ctx, handle)
    assert (seen, result.failed) == ([], True)


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_그래프_HTTP_취소가_실제_요청에도_전파되고_추가_조회하지_않는다(domain: str) -> None:
    entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return httpx.Response(200, json={"success": True, "data": _page(domain), "error": None})

    ctx = context()
    args = (
        {"project": PROJECT, "items": [ITEM]}
        if domain == "knowledge"
        else {"note": NOTE, "proposals": [ITEM]}
    )
    pending = asyncio.create_task(_execute(domain, args, ctx, handle))
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
    finally:
        release.set()
        await asyncio.gather(pending, return_exceptions=True)

    assert (len(seen), cancelled.is_set()) == (1, True)
