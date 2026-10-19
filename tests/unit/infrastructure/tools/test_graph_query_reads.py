"""다중 홉의 경로·목표 조건과 분기 이어읽기를 대조합니다."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.tools import default_catalog
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT, _read

ITEM = "0PR0P0SA10001"
OTHER = "0PR0P0SA10002"
RELATION = "0RE1AT10N0001"


def _page(domain: str, content: str = "저장된 이유") -> dict[str, Any]:
    approved = domain == "knowledge"
    ids_key = "itemIds" if approved else "proposalIds"
    position = {"afterRelationId": RELATION} if approved else {"afterSequence": 45}
    reference = {"type": "APPROVED", "itemId": ITEM, "revision": 3}
    items = (
        [{"reference": reference, "kind": "DECISION", "content": "출시 결정", "current": True}]
        if approved
        else [{"proposalId": ITEM, "revision": 3, "content": "출시 결정"}]
    )
    return {
        **({"approvalVersion": 4} if approved else {}),
        "relations": [
            {
                "hop": 3,
                "kind": "CAUSES",
                "reason": content,
                "source": {"itemId" if approved else "proposalId": OTHER, "revision": 2},
                "target": reference if approved else {"proposalId": ITEM, "revision": 3},
            }
        ],
        "items" if approved else "proposals": items,
        "matchedItemIds" if approved else "matchedProposalIds": [ITEM],
        "reachedDepth": 3,
        "relationQueries": 3,
        "truncated": True,
        "stopReason": "NODE_LIMIT",
        "continuations": [
            {ids_key: [ITEM, OTHER], **position, "remainingHops": 1, "hopOffset": 2},
            {ids_key: [OTHER], **position, "remainingHops": 2, "hopOffset": 1},
        ],
    }


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_다중_출발과_관계_배열을_줄이지_않고_반복_query로_보낸다(domain: str) -> None:
    approved = domain == "knowledge"
    roots = ["K1" if approved else "D1", OTHER, "0000000000003", "0000000000004"]
    args = {
        "project" if approved else "note": "P1" if approved else "N1",
        "items" if approved else "proposals": roots,
        "kinds": ["CAUSES", "SUPPORTS"],
        "hops": 3,
        "limit": 17,
        "direction": "INCOMING",
        "current_only": False,
        "target_kind": "ACTION_ITEM",
        "stop_on_target": False,
    }
    if approved:
        args |= {
            "target_assignee": "me",
            "target_status": "OPEN",
            "target_items": ["K1", OTHER],
            "target_due_before": "2026-10-31",
            "target_due_missing": False,
            "target_overdue": False,
        }
    else:
        args |= {"target_proposals": ["D1", OTHER]}
    seen, result = await _read(f"workspace_{domain}_relations", args, _page(domain))
    query = seen[0].url.params
    assert (
        len(seen),
        seen[0].url.path,
        query.get_list("itemIds" if approved else "proposalIds"),
        query.get_list("kinds"),
        query["direction"],
        query["targetKind"],
        {
            key: query.get(key)
            for key in (
                "targetAssignee",
                "targetStatus",
                "targetDueBefore",
                "targetDueMissing",
                "targetOverdue",
            )
        }
        if approved
        else {},
        query["hops"],
        query["limit"],
        query["stopOnTarget"],
        query["currentOnly"],
        query.get_list("targetItemIds" if approved else "targetProposalIds"),
        json.loads(result.text)["continuations"],
        result.failed,
    ) == (
        1,
        f"/internal/v2/{'projects' if approved else 'notes'}/{PROJECT if approved else NOTE}/query/{domain}-relations",
        [ITEM, *roots[1:]],
        ["CAUSES", "SUPPORTS"],
        "INCOMING",
        "ACTION_ITEM",
        {
            "targetAssignee": "me",
            "targetStatus": "OPEN",
            "targetDueBefore": "2026-10-31",
            "targetDueMissing": "false",
            "targetOverdue": "false",
        }
        if approved
        else {},
        "3",
        "17",
        "false",
        "false",
        [ITEM, OTHER],
        _page(domain)["continuations"],
        False,
    )


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_마지막_단계의_남은_관계를_같은_위치로_읽어도_인자를_앞당기지_않는다(
    domain: str,
) -> None:
    approved = domain == "knowledge"
    page = _page(domain)
    position = page["continuations"][0]
    args = {
        "project" if approved else "note": "P1" if approved else "N1",
        "items" if approved else "proposals": position["itemIds" if approved else "proposalIds"],
        "hops": position["remainingHops"],
        "stop_on_target": False,
        "current_only": False,
    }
    if approved:
        args |= {"approval_version": 4, "after_relation_id": position["afterRelationId"]}
    else:
        args |= {"after_sequence": position["afterSequence"]}
    a, first = await _read(f"workspace_{domain}_relations", args, page)
    b, retry = await _read(f"workspace_{domain}_relations", args, page)
    assert (str(a[0].url), first.text, a[0].url.params["hops"]) == (str(b[0].url), retry.text, "1")


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_긴_근거보다_앞에_모든_분기와_부분_일치를_남긴다(domain: str) -> None:
    args = (
        {"project": "P1", "items": ["K1"]}
        if domain == "knowledge"
        else {"note": "N1", "proposals": ["D1"]}
    )
    _, result = await _read(
        f"workspace_{domain}_relations",
        args,
        _page(domain, "긴 근거" * RENDERING.tool_result_chars),
    )
    message = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text,
            artifact=result,
            name=f"workspace_{domain}_relations",
            tool_call_id="g1",
        ),
    )
    assert all(
        fragment in message.content
        for fragment in [
            json.dumps(_page(domain)["continuations"], ensure_ascii=False),
            '"remainingHops": 1',
            '"remainingHops": 2',
            '"hopOffset": 2',
            '"stopReason": "NODE_LIMIT"',
            '"relationQueries": 3',
            f'"matched{"Item" if domain == "knowledge" else "Proposal"}Ids": ["{ITEM}"]',
        ]
    )


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
async def test_remainingHops_0을_자동_보정하거나_다른_조회로_바꾸지_않는다(domain: str) -> None:
    page = _page(domain)
    page["continuations"][0]["remainingHops"] = 0
    args = (
        {"project": "P1", "items": ["K1"]}
        if domain == "knowledge"
        else {"note": "N1", "proposals": ["D1"]}
    )
    seen, result = await _read(f"workspace_{domain}_relations", args, page)
    assert (len(seen), result.failed) == (1, True)


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
@pytest.mark.parametrize("status", [403, 409, 503])
async def test_그래프_실패_뒤_원본이나_현재_승인_판을_추가_조회하지_않는다(
    domain: str, status: int
) -> None:
    args = (
        {"project": "P1", "items": ["K1"]}
        if domain == "knowledge"
        else {"note": "N1", "proposals": ["D1"]}
    )
    seen, result = await _read(
        f"workspace_{domain}_relations",
        args,
        response=httpx.Response(
            status,
            json={"success": False, "error": {"code": "QUERY_FAILURE", "message": "읽기 실패"}},
        ),
    )
    assert (len(seen), result.failed) == (1, True)


def test_승인_지식_묶음은_구형_한_홉_도구를_노출하지_않는다() -> None:
    assert default_catalog(RENDERING).model_names({"project.knowledge"}, ()) == {
        "workspace_project_knowledge",
        "workspace_project_item",
        "workspace_knowledge_relations",
    }
