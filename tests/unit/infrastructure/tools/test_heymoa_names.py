"""승인 카드에 적을 이름 읽기: 인자와 바뀌기 전 값의 id 를 이름으로 풀고, 못 읽어도 막지 않는가."""

from typing import Any

import httpx

from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa.names import read_names
from tests.factories.chat import context

PROJECT = "0PR0JECT00001"
TASK = "0TASK00000001"
USER = "0VSER00000001"
GUEST = "0GVEST0000001"

DATA: dict[str, Any] = {
    "/projects": {"projects": [{"projectId": PROJECT, "name": "출시"}]},
    "/tasks": {"tasks": [{"taskId": TASK, "content": "보고서 초안"}]},
    "/members": {"members": [{"userId": USER, "name": "김멤버"}]},
    "/guests": {"guests": [{"guestId": GUEST, "displayName": "김손님"}]},
}


def _api(fail: bool = False) -> AgentApi:
    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            return httpx.Response(500, json={})
        data: Any = next((v for k, v in DATA.items() if request.url.path.endswith(k)), {})
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    client = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    return AgentApi(client, "token", None)


async def test_인자와_바뀌기_전_값의_id_를_이름으로_푼다() -> None:
    args = {"project_id": PROJECT, "task_id": TASK, "assignee": {"type": "GUEST", "id": GUEST}}
    before = {"assignee": {"type": "USER", "id": USER}}

    names = await read_names(args, before, _api(), context())

    assert names == {PROJECT: "출시", TASK: "보고서 초안", USER: "김멤버", GUEST: "김손님"}


async def test_본문_글에_든_id_꼴_낱말은_읽지_않는다() -> None:
    names = await read_names({"project_id": PROJECT, "content": TASK}, None, _api(), context())

    assert TASK not in names


async def test_못_읽으면_빈_이름이고_막지_않는다() -> None:
    names = await read_names({"project_id": PROJECT}, None, _api(fail=True), context())

    assert names == {}
