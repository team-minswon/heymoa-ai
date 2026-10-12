"""heymoa 쓰기 도구: server 짝 표의 이름, 승인 id·요청자 쿼리, 경로와 본문, 바뀌기 전 값이 없을 때의 멈춤."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, ValidationError

from heymoa.infrastructure.agent.chatbot.state import (
    APPROVAL_IDS,
    BEFORES,
    NAMES,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa import args as a
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.heymoa.befores import PREPARES
from heymoa.infrastructure.tools.heymoa.writes import NO_APPROVAL, NO_BEFORE, OVERWRITTEN
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import WORKSPACE_ID, context
from tests.factories.policies import RENDERING, tool_deps

SERVER_TOOL_NAMES = {
    "heymoa_create_note",
    "heymoa_update_note",
    "heymoa_create_agenda",
    "heymoa_update_agenda",
    "heymoa_delete_agenda",
    "heymoa_replace_note_participants",
    "heymoa_create_note_guest_participant",
    "heymoa_replace_note_guest_participants",
    "heymoa_create_review_item",
    "heymoa_update_review_item",
    "heymoa_create_task",
    "heymoa_update_task",
    "heymoa_assign_speakers",
    "heymoa_assign_speaker_label",
    "heymoa_assign_segment_speaker",
    "heymoa_mark_notification_read",
    "heymoa_batch_update_tasks",
    "heymoa_batch_create_tasks",
    "heymoa_batch_update_review_items",
    "heymoa_send_note_result_mail",
}
"""server `core/.../agentchat/domain/AgentWriteOperation.kt` 의 `toolName` 입니다(`1693fec7`).
승인 행의 `tool` 이 이 이름과 같아야 쓰기 가드를 지납니다."""

PROJECT = "0PR0JECT00001"
TASK = "0TASK00000001"
APPROVAL = "0APPROVAL0001"


def test_도구_이름이_server_짝_표와_같다() -> None:
    assert {
        spec.name for spec in tool_specs(RENDERING) if spec.kind == "write"
    } == SERVER_TOOL_NAMES


def test_모델에게_보이는_이름이_승인_행의_도구_이름이다() -> None:
    """승인 카드의 `tool` 은 계약 이름입니다. 점이 섞이면 server 가 짝을 못 찾습니다."""
    assert all(
        spec.name == spec.model_name for spec in tool_specs(RENDERING) if spec.kind == "write"
    )


async def _call(
    name: str,
    args: dict[str, Any],
    *,
    respond: Any = None,
    approval: str = APPROVAL,
    before: Any = None,
    names: dict[str, str] | None = None,
) -> tuple[list[httpx.Request], ToolResult]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = respond or {"data": {}, "target": {"kind": "TASK", "id": TASK}}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    deps = tool_deps(heymoa=api, external_writes=False)
    tools = [spec.build(deps) for spec in tool_specs(RENDERING) if spec.name == name]
    builder = StateGraph(ProviderState)
    builder.add_node("tools", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
    builder.add_edge(START, "tools")
    graph = builder.compile()
    call = {"id": "c1", "name": name, "args": args}
    state: dict[str, Any] = {
        PROVIDER_MESSAGES: [AIMessage("", tool_calls=[call])],
        APPROVAL_IDS: {"c1": approval} if approval else {},
        BEFORES: {"c1": before} if before is not None else {},
        NAMES: {"c1": names if names is not None else await tools_spec_names(name, args, before)},
    }
    out = await graph.ainvoke(state, context=context())  # type: ignore[call-overload]
    message = out[PROVIDER_MESSAGES][-1]
    # 인자 검증에 걸린 호출은 도구가 돌지 않아 결과 묶음 없이 오류 글만 옵니다.
    result = ToolResult.from_artifact(message.artifact) or ToolResult(
        text=str(message.content), failed=True
    )
    return seen, result


async def tools_spec_names(name: str, args: dict[str, Any], before: Any = None) -> dict[str, str]:
    """승인 노드 앞 준비 노드가 남기는 이름 표입니다. 카드를 만든 인자와 카드의 지문이 들어 있습니다."""
    spec = next(spec for spec in tool_specs(RENDERING) if spec.name == name)
    assert spec.names is not None
    return await spec.names(args, before, tool_deps(), context())


async def test_카드_뒤에_이름이나_바뀌기_전_값이_바뀌면_보내지_않는다() -> None:
    """사람이 승인한 근거는 카드입니다. 인자가 같아도 카드에 보인 이름·지금 값이 실행 때와 다르면 보내지 않습니다."""
    args = {"project_id": PROJECT, "task_id": TASK, "due": "2026-10-21"}
    before = {"content": "초안", "due": "2026-10-17", "assignee": None, "taskStatus": "OPEN"}
    names = await tools_spec_names("heymoa_update_task", args, before)
    seen, result = await _call(
        "heymoa_update_task", args, before={**before, "due": "2026-10-18"}, names=names
    )
    assert (seen, result.failed) == ([], True)


async def test_카드_뒤에_인자가_바뀌면_보내지_않는다() -> None:
    """카드를 만든 인자의 지문과 실행 인자가 다르면, 사람이 본 것과 다른 요청이라 server 를 부르지 않습니다."""
    names = await tools_spec_names("heymoa_create_task", {"project_id": PROJECT, "content": "초안"})
    seen, result = await _call(
        "heymoa_create_task", {"project_id": PROJECT, "content": "다른 내용"}, names=names
    )
    assert (seen, result.failed) == ([], True)


async def test_쓰기는_승인_id와_요청자를_쿼리에_싣는다() -> None:
    seen, _ = await _call("heymoa_create_task", {"project_id": PROJECT, "content": "초안"})

    assert dict(seen[0].url.params) == {"approvalId": APPROVAL, "requestedBy": ""}


async def test_경로는_턴의_워크스페이스와_인자로_채우고_본문에는_경로_인자가_없다() -> None:
    seen, _ = await _call(
        "heymoa_create_task", {"project_id": PROJECT, "content": "초안", "due": "2026-10-17"}
    )

    assert (seen[0].url.path, json.loads(seen[0].content)) == (
        f"/internal/v1/workspaces/{WORKSPACE_ID}/projects/{PROJECT}/tasks",
        {"content": "초안", "due": "2026-10-17"},
    )


async def test_바깥_쓰기_스위치가_꺼져도_heymoa_쓰기는_보낸다() -> None:
    """`EXTERNAL_WRITES_ENABLED` 는 Linear·GitHub 만 막습니다."""
    seen, _ = await _call("heymoa_create_task", {"project_id": PROJECT, "content": "초안"})

    assert len(seen) == 1


async def test_승인_id_가_없으면_보내지_않는다() -> None:
    seen, result = await _call(
        "heymoa_create_task", {"project_id": PROJECT, "content": "초안"}, approval=""
    )

    assert (seen, result.text) == ([], NO_APPROVAL)


async def test_고치는_쓰기는_바뀌기_전_값과_바꿀_칸만_싣는다() -> None:
    seen, _ = await _call(
        "heymoa_update_task",
        {"project_id": PROJECT, "task_id": TASK, "due": "2026-10-20"},
        before={"content": "초안", "due": "2026-10-17", "assignee": None, "taskStatus": "OPEN"},
    )

    assert json.loads(seen[0].content) == {"due": {"before": "2026-10-17", "value": "2026-10-20"}}


async def test_바뀌기_전_값이_없으면_고치는_쓰기를_보내지_않는다() -> None:
    seen, result = await _call(
        "heymoa_update_task", {"project_id": PROJECT, "task_id": TASK, "due": "2026-10-20"}
    )

    assert (seen, result.text) == ([], NO_BEFORE)


async def test_덮어쓴_필드를_결과에_알린다() -> None:
    _, result = await _call(
        "heymoa_update_task",
        {"project_id": PROJECT, "task_id": TASK, "content": "최종"},
        before={"content": "초안"},
        respond={"data": {}, "target": {"kind": "TASK", "id": TASK}, "overwritten": ["content"]},
    )

    assert OVERWRITTEN.format(fields="content") in result.text


async def test_일괄_결과는_항목별_거절을_센다() -> None:
    items = [{"status": 200, "body": {}}, {"status": 404, "body": {"error": {"code": "NF"}}}]
    _, result = await _call(
        "heymoa_batch_create_tasks",
        {
            "items": [
                {"project_id": PROJECT, "content": "가"},
                {"project_id": PROJECT, "content": "나"},
            ]
        },
        respond={"items": items},
    )

    assert "2건 중 1건 반영, 거절: 2번(NF)" in result.text


@pytest.mark.parametrize("note_id", ["../../callbacks/x", "0NOTE"])
async def test_경로에_실리는_id_는_TSID_모양만_받는다(note_id: str) -> None:
    seen, result = await _call("heymoa_create_agenda", {"note_id": note_id, "content": "안건"})

    assert (seen, result.failed) == ([], True)


NOTE = "0N0TE00000001"
ITEM = "0XTEM00000001"
ITEM2 = "0XTEM00000002"


async def test_검토_항목_일괄_수정은_항목_상태가_없어도_전부_반영으로_읽는다() -> None:
    """server `AgentBatchPatchResponse`: 한 트랜잭션이라 항목에 status 가 없고, 응답이 왔으면 전부 반영입니다."""
    respond = {
        "data": {"items": []},
        "target": {"kind": "MEETING_REVIEW", "id": NOTE},
        "items": [
            {"target": {"kind": "REVIEW_ITEM", "id": ITEM}, "overwritten": []},
            {"target": {"kind": "REVIEW_ITEM", "id": ITEM2}, "overwritten": ["due"]},
        ],
    }
    _, result = await _call(
        "heymoa_batch_update_review_items",
        {
            "note_id": NOTE,
            "items": [{"item_id": ITEM, "content": "가"}, {"item_id": ITEM2, "due": "2026-10-31"}],
        },
        before=[{"content": "옛"}, {"due": None}],
        respond=respond,
    )

    assert "2건 중 2건 반영" in result.text
    assert "거절" not in result.text
    assert OVERWRITTEN.format(fields="due") in result.text


async def test_할_일_일괄_수정은_항목별_덮어쓴_필드를_알린다() -> None:
    """server `AgentBatchWriteResponse`: 항목 body 는 AppResponse 이고 그 data 가 단건 쓰기 응답입니다."""
    written = {"data": {}, "target": {"kind": "TASK", "id": TASK}, "overwritten": ["assignee"]}
    items = [{"status": 200, "body": {"success": True, "data": written, "error": None}}]
    _, result = await _call(
        "heymoa_batch_update_tasks",
        {"items": [{"project_id": PROJECT, "task_id": TASK, "content": "최종"}]},
        before=[{"content": "초안"}],
        respond={"items": items},
    )

    assert "1건 중 1건 반영" in result.text
    assert OVERWRITTEN.format(fields="assignee") in result.text


@pytest.mark.parametrize("model", [a.TaskCreateArgs, a.TaskCreateItem])
def test_할_일_생성_담당에_화자_라벨은_받지_않는다(model: type[BaseModel]) -> None:
    """server `CreateProjectTaskRequest` 는 사람(USER·GUEST) 담당만 받습니다(400). 수정은 화자 라벨을 받습니다."""
    task = {
        "project_id": PROJECT,
        "content": "초안",
        "assignee": {"type": "SPEAKER_LABEL", "label": "A", "note_id": NOTE},
    }

    with pytest.raises(ValidationError):
        model.model_validate(task)


async def test_참석자_전원_메일의_명단은_지금_멤버인_참석자만이다() -> None:
    """server 는 참석자 중 지금 워크스페이스 멤버만 비교합니다. 떠난 사람이 명단에 있으면 409 입니다."""
    stay, left = "0VSER00000001", "0VSER00000002"
    data = {
        "/members": {"members": [{"userId": stay, "name": "남은 사람"}]},
        f"/notes/{NOTE}": {
            "noteId": NOTE,
            "participants": [
                {"userId": stay, "name": "남은 사람"},
                {"userId": left, "name": "떠난 사람"},
                {"guestId": "0GVEST0000001", "name": "손님"},
            ],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        found = next(v for k, v in data.items() if request.url.path.endswith(k))
        return httpx.Response(200, json={"success": True, "data": found, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    args = {"note_id": NOTE, "audience": "NOTE_PARTICIPANTS", "subject": "결과", "body": "본문"}

    before = await PREPARES["heymoa_send_note_result_mail"](args, api, context())

    assert before == {"recipients": ["남은 사람"], "userIds": [stay]}
