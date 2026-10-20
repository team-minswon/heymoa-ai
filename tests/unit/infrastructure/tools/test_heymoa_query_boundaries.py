"""회의 원본 페이지가 모델에게 전달될 때의 잘림 경계를 확인합니다."""

import json
from typing import Any

import pytest
from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_heymoa_reads import _read


@pytest.mark.parametrize(
    ("name", "args", "rows", "position"),
    [
        (
            "workspace_note_proposals",
            {},
            {"proposals": [{"proposalId": "0PR0P0SA10001", "revision": 3, "content": "본문표식"}]},
            {"hasMore": True, "nextProposalId": "0PR0P0SA10001", "nextRevision": 3},
        ),
        (
            "workspace_note_proposal",
            {"proposal": "D1"},
            {
                "proposal": {"proposalId": "0PR0P0SA10001", "revision": 3, "content": "본문표식"},
                "citations": [],
                "agendas": [],
            },
            {
                "hasMoreEvidence": True,
                "nextCitationId": "0C1TAT10N0001",
                "hasMoreAgendas": True,
                "nextAgendaId": "0AGENDA000001",
            },
        ),
        (
            "workspace_note_transcript",
            {"through_sequence": 600},
            {"segments": [{"sequence": 42, "text": "본문표식"}]},
            {
                "throughSequence": 600,
                "nextAfterSequence": 42,
                "hasMore": True,
                "meetingEnded": False,
            },
        ),
    ],
)
async def test_긴_원문을_정규화해도_같은_페이지의_모든_이어읽기_위치를_남긴다(
    name: str, args: dict[str, Any], rows: dict[str, Any], position: dict[str, Any]
) -> None:
    page = json.loads(
        json.dumps(rows, ensure_ascii=False).replace(
            "본문표식", "긴 원문" * RENDERING.tool_result_chars
        )
    )
    page.update(position)
    _, result = await _read(name, {"note": "N1", **args}, page)
    shown = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(content=result.text, artifact=result, name=name, tool_call_id="c1"),
    )
    artifact = ToolResult.from_artifact(shown.artifact)
    assert (
        len(shown.content) < len(result.text),
        all(
            json.dumps({key: value}, ensure_ascii=False)[1:-1] in shown.content
            for key, value in position.items()
        ),
        artifact is not None and artifact.text == shown.content,
        shown.status,
    ) == (True, True, True, "success")


@pytest.mark.parametrize("long_field", ["citation", "proposal"])
async def test_필드_순서와_긴_원문에_상관없이_명제_선택판과_두_위치를_남긴다(
    long_field: str,
) -> None:
    long_text = "긴 원문" * RENDERING.tool_result_chars
    page = {
        "citations": [{"text": long_text if long_field == "citation" else "근거"}],
        "proposal": {
            "content": long_text if long_field == "proposal" else "결정",
            "revision": 7,
            "proposalId": "0PR0P0SA10001",
        },
        "agendas": [],
        "hasMoreEvidence": True,
        "nextCitationId": "0C1TAT10N0001",
        "hasMoreAgendas": True,
        "nextAgendaId": "0AGENDA000001",
    }
    _, result = await _read("workspace_note_proposal", {"note": "N1", "proposal": "D1"}, page)
    shown = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text, artifact=result, name="workspace_note_proposal", tool_call_id="c1"
        ),
    )
    expected = {
        "proposalId": "0PR0P0SA10001",
        "revision": 7,
        "nextCitationId": "0C1TAT10N0001",
        "nextAgendaId": "0AGENDA000001",
    }
    missing = [
        key
        for key, value in expected.items()
        if json.dumps({key: value}, ensure_ascii=False)[1:-1] not in shown.content
    ]
    assert (json.loads(result.text) == page, missing) == (True, [])
