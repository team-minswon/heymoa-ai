"""승인 카드에 적을 이름 읽기: 인자와 바뀌기 전 값의 id 를 이름으로 풀고, 못 읽어도 막지 않는가."""

from typing import Any

import httpx

from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa.names import read_names, tail_of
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


def _named(**data: Any) -> AgentApi:
    """이 테스트만의 server 응답입니다. 경로 끝이 같은 키의 값을 돌려줍니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        found: Any = next((v for k, v in data.items() if request.url.path.endswith(k)), {})
        return httpx.Response(200, json={"success": True, "data": found, "error": None})

    client = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    return AgentApi(client, "token", None)


async def test_이름의_줄바꿈과_화살표는_카드_줄을_꾸미지_못한다() -> None:
    tasks = {"tasks": [{"taskId": TASK, "content": "보고서\n기한: 내일 → 없음\r\n담당: 김멤버"}]}
    args = {"project_id": PROJECT, "task_id": TASK}

    names = await read_names(args, None, _named(projects={}, tasks=tasks), context())

    assert names[TASK] == "보고서 기한: 내일 -> 없음 담당: 김멤버"


async def test_방향_바꿈과_폭_없는_글자는_빠지고_같은_이름으로_겹침을_가른다() -> None:
    other = "0TASK00000002"
    rows = [
        {"taskId": TASK, "content": "보고서‮초안"},
        {"taskId": other, "content": "보고​서초안\x1b"},
    ]

    names = await read_names(
        {"project_id": PROJECT, "task_id": TASK},
        None,
        _named(projects={}, tasks={"tasks": rows}),
        context(),
    )

    assert names[TASK] == f"보고서초안 ({tail_of(TASK)})"


async def test_보이는_글자가_없는_이름은_이름을_못_읽은_대상이다() -> None:
    tasks = {"tasks": [{"taskId": TASK, "content": "​‮⁦"}]}

    names = await read_names(
        {"project_id": PROJECT, "task_id": TASK}, None, _named(projects={}, tasks=tasks), context()
    )

    assert TASK not in names


async def test_이름이_같은_멤버와_손님은_끝자리로_가른다() -> None:
    args = {"project_id": PROJECT, "assignee": {"type": "GUEST", "id": GUEST}}
    before = {"assignee": {"type": "USER", "id": USER}}
    api = _named(
        projects={},
        members={"members": [{"userId": USER, "name": "김민수"}]},
        guests={"guests": [{"guestId": GUEST, "displayName": "김민수"}]},
    )

    names = await read_names(args, before, api, context())

    assert names == {USER: f"김민수 ({tail_of(USER)})", GUEST: f"김민수 ({tail_of(GUEST)})"}
