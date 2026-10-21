"""검색한 명제의 판을 실제 서버 후보 조회로 읽어 모델에 전달하는지 확인합니다."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid
from tests.e2e.pair.conftest import TASK_UTTERANCE, WORKSPACE, wait_until

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

Sql = Callable[[str], str]
Api = Callable[..., tuple[int, Any]]
Model = Callable[..., dict[str, Any]]
Frames = Callable[[str], list[dict[str, Any]]]


@pytest.fixture
def indexed_decision(seed: Callable[..., None], server_sql: Sql, ai_sql: Sql) -> dict[str, Any]:
    """다른 사례가 철회·수정하지 않는 회의에서 실제 결정과 같은 판의 색인을 기다립니다."""
    prefix = "0" + new_tsid().to_string()[-9:]
    note = f"{prefix}N01"
    seed(prefix, "init")
    raw = wait_until(
        lambda: server_sql(
            f"SELECT json_build_object('note_id', '{note}', 'id', p.proposal_id, 'revision', p.revision, "
            "'content', p.content) FROM proposals p "
            "JOIN proposal_changes c ON c.id = p.origin_change_id "
            "JOIN transcript_analysis_runs r ON r.id = c.run_id "
            f"WHERE r.note_id = '{note}' AND p.kind = 'DECISION' "
            "AND p.content LIKE '%배포%' AND NOT EXISTS "
            "(SELECT 1 FROM proposals newer WHERE newer.proposal_id = p.proposal_id "
            "AND newer.revision > p.revision) ORDER BY p.proposal_id LIMIT 1"
        ),
        bool,
        seconds=180,
    )
    decision: dict[str, Any] = json.loads(raw)
    # 다음 배치의 원본 스냅숏이 앞선 배치에서 만든 결정을 색인에 싣습니다.
    seed(prefix, "say", TASK_UTTERANCE)
    wait_until(
        lambda: ai_sql(
            "SELECT count(*) > 0 FROM candidate_index "
            f"WHERE note_id = '{note}' AND candidate_id = '{decision['id']}' "
            f"AND revision = {int(decision['revision'])}"
        ),
        lambda value: value == "t",
        seconds=180,
    )
    return decision


def _ask(server_api: Api, turn_frames: Frames, note_id: str) -> list[dict[str, Any]]:
    status, created = server_api(
        "POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "명제 후보 왕복"}
    )
    assert status == 201, created
    status, sent = server_api(
        "POST",
        f"/v1/agent-chats/{created['data']['chatId']}/messages",
        {
            "message": "이 회의의 현재 배포 결정을 찾아 주세요",
            "noteIds": [note_id],
            "projectIds": [],
        },
    )
    assert status == 202, sent
    return turn_frames(sent["data"]["turnId"])


def _search_outputs(inputs: list[Any]) -> dict[str, str]:
    items = [item for batch in inputs if isinstance(batch, list) for item in batch]
    calls = {
        item["call_id"]
        for item in items
        if isinstance(item, dict)
        and item.get("type") == "function_call"
        and item.get("name") == "proposals_search"
    }
    return {
        item["call_id"]: str(item["output"])
        for item in items
        if isinstance(item, dict)
        and item.get("type") == "function_call_output"
        and item.get("call_id") in calls
    }


def test_검색한_명제_판을_실제_서버에서_읽어_모델에_전달합니다(
    indexed_decision: dict[str, Any],
    server_api: Api,
    turn_frames: Frames,
    fake_model: Model,
) -> None:
    """도구 선택은 대본이고, 본문·판·범위 안내와 성공 프레임은 실제 왕복 결과입니다."""
    steps = [
        {"name": "meetings_explore", "args": {"question": "현재 배포 결정", "goal": "현재 결정"}},
        {
            "name": "proposals_search",
            "args": {"notes": ["N1"], "queries": [indexed_decision["content"]]},
        },
        {"name": "report_findings", "args": None},
    ]
    since = fake_model("/seen")["count"]
    fake_model("/configure", {"TOOLCALL": "1", "TOOLCALL_PLAN": json.dumps(steps)})
    try:
        frames = _ask(server_api, turn_frames, indexed_decision["note_id"])
        outputs = _search_outputs(fake_model(f"/seen?since={since}")["inputs"])
    finally:
        fake_model("/configure", {})

    assert len(outputs) == 1, outputs
    call_id, body = next(iter(outputs.items()))
    result = next(
        frame
        for frame in frames
        if frame["event"] == "tool_call_result" and frame["toolCallId"] == call_id
    )
    selected_line = any(
        line.startswith("- [D")
        and " 결정 · " in line
        and line.endswith(f" · {indexed_decision['content']} · {indexed_decision['revision']}판")
        for line in body.splitlines()
    )
    assert (
        selected_line,
        "이번 검색 후보만 확인했으며 후보 묶음의 끝은 전체 검색의 끝이 아닙니다." in body,
        result["status"],
        frames[-1]["event"],
    ) == (True, True, "success", "message_end")
