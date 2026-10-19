"""가려진 본문을 다음 페이지로 건너뛰지 않도록 조회 출력을 확인합니다."""

import json

import pytest
from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_graph_query_boundaries import _high_degree_page
from tests.unit.infrastructure.tools.test_heymoa_reads import _read
from tests.unit.infrastructure.tools.test_knowledge_query_reads import _source


def _shown(name: str, result: ToolResult) -> str:
    return normalize_output(
        default_catalog(RENDERING),
        ToolMessage(content=result.text, artifact=result, name=name, tool_call_id="page"),
    ).content


@pytest.mark.parametrize("domain", ["knowledge", "proposal"])
@pytest.mark.parametrize("nodes_first", [False, True])
async def test_큰_참조표보다_관계_이유를_먼저_보이고_원본과_이어읽기는_보존한다(
    domain: str,
    nodes_first: bool,
) -> None:
    args, page = _high_degree_page(domain)
    rows = "items" if domain == "knowledge" else "proposals"
    matched = "matchedItemIds" if domain == "knowledge" else "matchedProposalIds"
    page["relations"] = page["relations"][:50]
    page[rows] = page[rows][:51]
    references = [
        item["reference"]
        if domain == "knowledge"
        else {"proposalId": item["proposalId"], "revision": 1}
        for item in page[rows]
    ]
    ids = [
        reference["itemId" if domain == "knowledge" else "proposalId"] for reference in references
    ]
    for index, relation in enumerate(page["relations"]):
        relation.update(source=references[0], target=references[index + 1])
    page[matched] = ids[1:4]
    id_key = "itemIds" if domain == "knowledge" else "proposalIds"
    position_key = "afterRelationId" if domain == "knowledge" else "afterSequence"
    page["continuations"] = [
        {
            id_key: ids[:1],
            position_key: "0000000000450" if domain == "knowledge" else 450,
            "remainingHops": 3,
            "hopOffset": 0,
        },
        *[
            {
                id_key: ids[index : index + 20],
                position_key: None if domain == "knowledge" else 0,
                "remainingHops": 2,
                "hopOffset": 1,
            }
            for index in range(1, 51, 20)
        ],
    ]
    page["relations"][0]["reason"] = "최초 승인자를 중복 배정할 수 없습니다."
    if nodes_first:
        page = {rows: page[rows], **{key: value for key, value in page.items() if key != rows}}
    args["limit"] = 50
    args["items" if domain == "knowledge" else "proposals"] = ids[:1]
    args["target_items" if domain == "knowledge" else "target_proposals"] = ids[1:4]
    name = f"workspace_{domain}_relations"

    requests, result = await _read(name, args, page)
    raw = json.loads(result.text)
    references = raw.pop("references")
    shown = _shown(name, result)
    assert raw == page
    assert (len(requests), result.failed, result.found, len(references)) == (1, False, 50, 51)
    assert result.text.index('"relations"') < result.text.index('"references"')
    assert page["relations"][0]["reason"] in shown
    assert json.dumps(page["continuations"], ensure_ascii=False) in shown
    assert json.dumps(page[matched], ensure_ascii=False) in shown
    assert result.notice in shown
    assert "보이지 않은 본문도 건너뜁니다" in result.notice
    assert "같은 시작·필터·기존 페이지 위치" in result.notice


async def test_잘린_전사_페이지를_줄여_다시_읽을_때_끝_경계와_기존_위치를_유지한다() -> None:
    args = {"note": "N1", "after_sequence": 10, "through_sequence": 600, "limit": 50}
    page = {
        "segments": [
            {"sequence": 11, "text": "첫 발언"},
            {"sequence": 12, "text": "긴 발언" * RENDERING.tool_result_chars},
        ],
        "hasMore": True,
        "nextAfterSequence": 12,
        "throughSequence": 600,
        "meetingEnded": True,
    }
    name = "workspace_note_transcript"
    large_requests, large = await _read(name, args, page)
    small_requests, small = await _read(
        name,
        args | {"limit": 1},
        page | {"segments": page["segments"][:1], "nextAfterSequence": 11},
    )
    assert len(large_requests) == len(small_requests) == 1
    assert (large.failed, small.failed, bool(large.notice), small.notice) == (
        False,
        False,
        True,
        "",
    )
    assert json.loads(large.text) == page
    assert json.loads(small.text)["segments"] == page["segments"][:1]
    assert dict(large_requests[0].url.params) | {"limit": "1"} == dict(small_requests[0].url.params)
    assert small_requests[0].url.params["afterSequence"] == "10"
    assert small_requests[0].url.params["throughSequence"] == "600"


@pytest.mark.parametrize("part", ["item", "evidence", "proposal", "citation"])
async def test_직접_항목이나_근거_하나가_길어도_선택판과_독립_페이지_위치를_안내와_함께_남긴다(
    part: str,
) -> None:
    text = "긴 원문" * RENDERING.tool_result_chars
    if part in {"proposal", "citation"}:
        name, args = "workspace_note_proposal", {"note": "N1", "proposal": "D1"}
        page = {
            "citations": [{"text": text if part == "citation" else "근거"}],
            "proposal": {
                "content": text if part == "proposal" else "결정",
                "revision": 7,
                "proposalId": "0PR0P0SA10001",
            },
            "agendas": [],
            "hasMoreEvidence": True,
            "nextCitationId": "0C1TAT10N0001",
            "hasMoreAgendas": True,
            "nextAgendaId": "0AGENDA000001",
        }
        selected = '"revision": 7'
        cursors = ["0C1TAT10N0001", "0AGENDA000001"]
    else:
        name, args = "workspace_project_item", {"project": "P1", "item": "K1"}
        page = _source()
        if part == "item":
            page["item"]["content"] = text
        else:
            page["evidence"]["items"][0]["text"] = text
        selected = '"K1"'
        cursors = ["0RE1AT10N0001", "0EV1DENCE0001", "0S0RCE0000001"]
    requests, result = await _read(name, args, page)
    shown = _shown(name, result)
    assert {
        key: value
        for key, value in json.loads(result.text).items()
        if key not in {"references", "pagePositions"}
    } == page
    assert (len(requests), result.failed) == (1, False)
    assert all(cursor in shown for cursor in cursors)
    assert selected in shown
    assert "보인 구간만 근거" in result.notice
    assert result.notice in shown


async def test_한도_이내_페이지에는_잘림_안내를_붙이지_않는다() -> None:
    _, result = await _read("workspace_project_item", {"project": "P1", "item": "K1"}, _source())
    assert (result.failed, result.notice) == (False, "")
