"""승인 지식 v2 페이지의 선택판·출처·독립 이어읽기를 확인합니다."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.tools import default_catalog
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_heymoa_reads import PROJECT, _read

ITEM = "0PR0P0SA10001"
REFERENCE = {"type": "APPROVED", "itemId": ITEM, "revision": 3}


def _source(content: str = "출시 확정") -> dict[str, Any]:
    return {
        "approvalVersion": 4,
        "item": {"reference": REFERENCE, "kind": "DECISION", "content": content, "current": True},
        "relations": {"items": [], "hasMore": True, "nextAfterId": "0RE1AT10N0001"},
        "evidence": {
            "items": [
                {
                    "segmentId": "0SEGMENT00001",
                    "text": "출시합니다",
                    "speaker": {"name": "가영", "userId": "0USER00000001"},
                }
            ],
            "hasMore": True,
            "nextAfterId": "0EV1DENCE0001",
        },
        "origins": {
            "items": [
                {
                    "sourceItemId": "0S0RCE0000001",
                    "noteId": "0N0TE00000001",
                    "originalProposal": {"proposalId": ITEM, "revision": 2},
                }
            ],
            "hasMore": True,
            "nextAfterId": "0S0RCE0000001",
        },
    }


async def test_K_번호의_선택판과_세_독립_커서를_원본_조회에_싣는다() -> None:
    seen, result = await _read(
        "workspace_project_item",
        {
            "project": "P1",
            "item": "K1",
            "after_relation_id": "0RE1AT10N0001",
            "relation_limit": 2,
            "after_evidence_id": "0EV1DENCE0001",
            "evidence_limit": 3,
            "after_source_item_id": "0S0RCE0000001",
            "source_limit": 4,
        },
        _source(),
    )
    assert (seen[0].url.path, dict(seen[0].url.params), json.loads(result.text)) == (
        f"/internal/v2/projects/{PROJECT}/query/knowledge/{ITEM}",
        {
            "approvalVersion": "4",
            "revision": "3",
            "afterRelationId": "0RE1AT10N0001",
            "relationLimit": "2",
            "afterEvidenceId": "0EV1DENCE0001",
            "evidenceLimit": "3",
            "afterSourceItemId": "0S0RCE0000001",
            "sourceLimit": "4",
        },
        {
            "references": {"K1": REFERENCE},
            "pagePositions": {
                key: {"hasMore": True, "nextAfterId": _source()[key]["nextAfterId"]}
                for key in ("relations", "evidence", "origins")
            },
            **_source(),
        },
    )


async def test_목록은_승인_판과_종류를_유지하고_한_페이지만_읽는다() -> None:
    page = {
        "approvalVersion": 4,
        "items": [{"reference": REFERENCE, "content": "보고"}],
        "hasMore": True,
        "nextItemId": ITEM,
    }
    seen, result = await _read(
        "workspace_project_knowledge",
        {
            "project": "P1",
            "kind": "STATUS_REPORT",
            "current_only": False,
            "limit": 9,
            "approval_version": 4,
            "after_item_id": ITEM,
        },
        page,
    )
    assert (len(seen), dict(seen[0].url.params), json.loads(result.text)) == (
        1,
        {
            "kind": "STATUS_REPORT",
            "currentOnly": "false",
            "limit": "9",
            "approvalVersion": "4",
            "afterItemId": ITEM,
        },
        {"references": {"K1": REFERENCE}, **page},
    )


@pytest.mark.parametrize(
    "args",
    [
        {"item": "K9"},
        {"item": "K1", "approval_version": 5},
        {"item": "K1", "revision": 4},
        {"project": "0PR0JECT00002", "item": "K1"},
        {"item": ITEM, "after_evidence_id": "0EV1DENCE0001"},
        {"item": "../other"},
    ],
)
async def test_모르는_번호나_다른_선택판은_조회하지_않는다(args: dict[str, Any]) -> None:
    seen, result = await _read("workspace_project_item", {"project": "P1", **args}, _source())
    assert (seen, result.failed) == ([], True)


async def test_raw_ID는_원본을_직접_읽고_같은_선택판의_K_번호를_붙인다() -> None:
    seen, result = await _read(
        "workspace_project_item", {"project": PROJECT, "item": ITEM}, _source()
    )
    assert (len(seen), seen[0].url.path, json.loads(result.text)["references"]) == (
        1,
        f"/internal/v2/projects/{PROJECT}/query/knowledge/{ITEM}",
        {"K1": REFERENCE},
    )


@pytest.mark.parametrize("status", [403, 409, 503])
async def test_원본_실패는_구형_경로나_최신_판을_추가_조회하지_않는다(status: int) -> None:
    seen, result = await _read(
        "workspace_project_item",
        {"project": "P1", "item": "K1"},
        response=httpx.Response(
            status,
            json={"success": False, "error": {"code": "QUERY_FAILURE", "message": "읽기 실패"}},
        ),
    )
    assert (len(seen), result.failed) == (1, True)


async def test_긴_내용_앞에_선택판과_모든_출처_위치를_보존한다() -> None:
    _, result = await _read(
        "workspace_project_item",
        {"project": "P1", "item": "K1"},
        _source("긴 본문" * RENDERING.tool_result_chars),
    )
    message = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text, artifact=result, name="workspace_project_item", tool_call_id="c1"
        ),
    )
    assert all(
        text in message.content
        for text in [
            "pagePositions",
            "relations",
            "evidence",
            "origins",
            "0RE1AT10N0001",
            "0EV1DENCE0001",
            "0S0RCE0000001",
            "K1",
            '"revision": 3',
        ]
    )
