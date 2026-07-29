# Linear 이슈 필드 지정 구현 계획

> **이 계획은 재구성 전 구조를 가리킵니다.** 착수 당시 Linear 도구는
> `tools/external.py` 한 파일에 있었고 실패는 마커 문자열로 표시했습니다. 작업 중 dev가
> APP-267·268·270으로 `tools/providers/linear.py` + `ToolResult`로 갈아엎어서, 구현은
> 이 계획의 **판단**을 그대로 옮기되 파일과 헬퍼 이름은 전부 달라졌습니다. 실제로 shipped된
> 모양은 [`spec.md`](spec.md)를 보세요. 아래 기준선 `213 passed / 3 failed`도 그 시점 값입니다.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 챗봇이 Linear 이슈를 만들거나 고칠 때 담당자·우선순위·라벨·상태·마감일·프로젝트를 실제 필드로 설정한다.

**Architecture:** 도구를 직접 정의하는 기존 방식을 유지한다. 조회는 `linear.list_projects`를 `linear.list_team_options`로 넓혀 흡수하고(프로젝트·멤버·상태 + 루트 `issueLabels`를 GraphQL 한 번에), 쓰기는 `linear.update_issue` 하나를 더한다. `ToolSpec.kind="write"`가 APP-79 승인 게이트를 자동으로 물어오므로 게이트 코드는 안 건드린다.

**Tech Stack:** Python 3.12, LangChain `@tool` + LangGraph `ToolRuntime`, httpx, Linear GraphQL API, pytest.

## Global Constraints

- 설계 원본은 [`spec.md`](spec.md)다. 이 계획과 어긋나면 spec이 이긴다.
- 도구 이름은 `^[a-zA-Z0-9_-]+$`를 지킨다. 계약 이름(`linear.update_issue`)의 점은 `ToolSpec.model_name`이 밑줄로 바꾼다. `@tool("...")`에 넘기는 실제 이름은 **밑줄 형태**여야 한다 — `test_모든_도구의_실제_이름이_선언과_같다`가 여기서 깨진다.
- docstring·주석·사용자에게 보이는 문자열은 **존댓말**이다. 이 문서 같은 `docs/` 산문만 평어다.
- docstring에 점 이름(`notes.read` 등)을 쓰지 않는다. 모델이 그대로 부르면 실행되지 않는다.
- 실패는 예외로 올리지 않고 `tool_error(...)` 문자열로 돌린다. 예외를 올리면 `ToolNode`가 다시 던져 턴이 죽는다.
- 커밋 제목은 `<type>(scope): 한글 명사형`이다. 서술어로 끝내지 않는다.
- `asyncio_mode = "auto"`다(`pyproject.toml:97`). 비동기 테스트에 `@pytest.mark.asyncio`를 붙이지 않는다.
- 검사 넷을 다 돌린다: `uv run ruff check .`, `uv run mypy`, `uv run lint-imports --cache-dir .cache/import-linter`, `uv run pytest`.

## 작업 순서

```mermaid
flowchart LR
    T1["Task 1<br/>`list_team_options`<br/>개명·확장"] --> T3["Task 3<br/>`create_issue`<br/>필드 확장"]
    T2["Task 2<br/>`search_issues`<br/>+UUID +라벨"] --> T4["Task 4<br/>`update_issue`<br/>신규 · write"]
    T1 --> T4
    T3 --> T4
```

Task 1과 2는 서로 독립이다. Task 4는 앞의 셋이 다 끝난 뒤에 한다 — 테스트 헬퍼(Task 1이 만든다)와 id 확보 경로(Task 2)를 둘 다 쓴다.

## 파일 구조

| 파일 | 책임 | 이 계획에서 |
|---|---|---|
| `src/heymoa_ai/infrastructure/chat/tools/external.py` | 외부 provider 도구 정의와 GraphQL 문서 | 수정 (Task 1~4) |
| `src/heymoa_ai/infrastructure/chat/tools/registry.py` | `ToolSpec` 목록. `kind`가 승인 게이트를, `credential`이 바인딩 필터를 먹인다 | 수정 (Task 1, 4) |
| `tests/unit/test_linear_tools.py` | **신규.** Linear 도구가 GraphQL에 실제로 뭘 싣는지 | 생성 (Task 1), 추가 (Task 2~4) |
| `tests/unit/test_chat_tools.py` | 레지스트리·바인딩·이름 규칙 | 수정 (Task 1, 4) |

새 테스트 파일을 만드는 이유는 `test_chat_tools.py`가 "모델에게 보이는 스키마"를 보는 파일이고, 이쪽은 "네트워크로 나가는 payload"를 보기 때문이다. 대역 transport와 `ToolRuntime` 조립이 필요해 준비물이 다르다.

---

### Task 1: `list_team_options` — 조회 도구 개명·확장

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py` (`PROJECTS_QUERY`, `build_linear_list_projects`, `__all__`)
- Modify: `src/heymoa_ai/infrastructure/chat/tools/registry.py:64-69`
- Modify: `tests/unit/test_chat_tools.py:102-106`
- Test: `tests/unit/test_linear_tools.py` (신규)

**Interfaces:**
- Consumes: 기존 `_post`, `_linear_data`, `_token`, `LINEAR_API`.
- Produces: `build_linear_list_team_options(deps: ChatDeps) -> BaseTool` — 모델 이름 `linear_list_team_options`, 인자 `team_id: str`. 테스트 헬퍼 `_runtime()`, `_deps(route)`, `_captured` 를 `tests/unit/test_linear_tools.py`에 남긴다. Task 2~4가 이 셋을 그대로 쓴다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_linear_tools.py`를 새로 만든다.

```python
"""Linear 도구가 GraphQL로 실제로 무엇을 보내는지 봅니다.

`test_chat_tools.py`는 **모델에게 보이는 스키마**를 봅니다. 이 파일은 **네트워크로 나가는
payload**를 봅니다. 도구를 직접 부르려면 `ToolRuntime`을 손으로 조립해야 해서 준비물이
다릅니다.
"""

import json
from typing import Any

import httpx
from langchain.tools import ToolRuntime

from heymoa_ai.domain.entities.chat import ChatTurn
from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.external import (
    build_linear_list_team_options,
)
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps


def _runtime(token: str = "linear-token") -> Any:
    """`ToolNode`가 주입하는 것을 손으로 만듭니다. `credentials`만 실제로 쓰입니다."""
    turn = ChatTurn(
        chat_id="0CHAT0000001",
        message="이슈로 만들어 주세요",
        scope="workspace",
        workspace_id="0WORK0000001",
        credentials={"linear": token},
    )
    return ToolRuntime(
        state={},
        context=ChatContext(turn=turn),
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


def _deps(body: dict[str, Any], sent: list[dict[str, Any]]) -> ChatDeps:
    """`body`를 그대로 돌려주고 보낸 payload를 `sent`에 쌓는 대역입니다."""

    def route(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    return ChatDeps(
        context_client=None,  # type: ignore[arg-type]
        embeddings=None,
        store=None,  # type: ignore[arg-type]
        external_transport=httpx.MockTransport(route),
    )


TEAM_OPTIONS_BODY: dict[str, Any] = {
    "data": {
        "team": {
            "projects": {"nodes": [{"id": "P1", "name": "Sprint 2", "state": "planned"}]},
            "members": {"nodes": [{"id": "U1", "name": "한지원"}]},
            "states": {"nodes": [{"id": "S1", "name": "Todo"}]},
        },
        "issueLabels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}, {"id": "L2", "name": "Bug"}]},
    }
}


async def test_팀_옵션이_네_묶음을_한_번에_돌려준다() -> None:
    """**호출은 한 번입니다.** 사람·라벨·상태를 도구 셋으로 쪼개면 모델 왕복이 세 번이 됩니다."""
    sent: list[dict[str, Any]] = []
    tool = build_linear_list_team_options(_deps(TEAM_OPTIONS_BODY, sent))

    result = await tool.coroutine(team_id="T1", runtime=_runtime())

    assert len(sent) == 1
    assert sent[0]["variables"] == {"teamId": "T1"}
    for expected in ("Sprint 2", "한지원", "Todo", "heymoa-ai"):
        assert expected in result


async def test_전역_라벨이_팀_라벨과_함께_나온다() -> None:
    """`Bug`·`Improvement`·`Feature`는 팀에 안 걸린 전역 라벨입니다. `team { labels }`로 짜면
    이 셋을 못 봅니다. 그래서 라벨만 루트 `issueLabels`에서 가져옵니다."""
    sent: list[dict[str, Any]] = []
    tool = build_linear_list_team_options(_deps(TEAM_OPTIONS_BODY, sent))

    result = await tool.coroutine(team_id="T1", runtime=_runtime())

    assert "issueLabels" in sent[0]["query"]
    assert "Bug" in result
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -v`
Expected: FAIL — `ImportError: cannot import name 'build_linear_list_team_options'`

- [ ] **Step 3: 쿼리를 갈아끼운다**

`external.py`의 `PROJECTS_QUERY`를 지우고 그 자리에 넣는다.

```python
TEAM_OPTIONS_QUERY = """
query TeamOptions($teamId: String!) {
  team(id: $teamId) {
    projects(first: 50) { nodes { id name state } }
    members(first: 50) { nodes { id name } }
    states(first: 20) { nodes { id name } }
  }
  issueLabels(first: 50) { nodes { id name } }
}
"""
```

`issueLabels`가 `team` 밖인 것이 요점이다. 루트 쿼리라 팀에 안 걸린 전역 라벨까지 나온다.

- [ ] **Step 4: 도구를 갈아끼운다**

`build_linear_list_projects`를 통째로 아래로 바꾼다.

```python
def build_linear_list_team_options(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_team_options")
    async def linear_list_team_options(team_id: str, runtime: ToolRuntime[ChatContext]) -> str:
        """팀 하나의 프로젝트·담당자 후보·상태·라벨을 한 번에 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 이슈를 만들거나 고치기 전에
        이 도구로 `project_id`·`assignee_id`·`state_id`·`label_ids`를 고릅니다.
        후보가 하나면 그것을 쓰고, 여럿이면 사용자에게 **이름으로** 물어봅니다.
        id는 사용자에게 보여주지 않습니다.

        프로젝트는 상태가 함께 나옵니다. `completed`인 프로젝트에는 새 이슈를 넣지 않습니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": TEAM_OPTIONS_QUERY, "variables": {"teamId": team_id}},
        )
        if isinstance(body, str):
            return body
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        team = data.get("team") or {}
        parts: list[str] = []
        projects = team.get("projects", {}).get("nodes", [])
        if projects:
            lines = "\n".join(f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in projects)
            parts.append(f"[프로젝트]\n{lines}")
        for title, nodes in (
            ("담당자", team.get("members", {}).get("nodes", [])),
            ("상태", team.get("states", {}).get("nodes", [])),
            ("라벨", data.get("issueLabels", {}).get("nodes", [])),
        ):
            if nodes:
                lines = "\n".join(f"- {n['name']} · id: {n['id']}" for n in nodes)
                parts.append(f"[{title}]\n{lines}")
        if not parts:
            return "그 팀에서 찾은 항목이 없습니다. 프로젝트·담당자 없이 이슈를 만들 수 있습니다."
        return "\n".join(parts)

    return linear_list_team_options
```

`__all__`에서 `"build_linear_list_projects"`를 `"build_linear_list_team_options"`로 바꾼다 (알파벳 순서를 지킨다 — ruff의 `RUF022`가 본다).

- [ ] **Step 5: 레지스트리를 맞춘다**

`registry.py`의 import에서 `build_linear_list_projects`를 `build_linear_list_team_options`로 바꾸고, `TOOLS`의 해당 항목을 바꾼다.

```python
    ToolSpec(
        name="linear.list_team_options",
        kind="read",
        credential="linear",
        build=build_linear_list_team_options,
    ),
```

- [ ] **Step 6: 기존 테스트의 단정을 맞춘다**

`tests/unit/test_chat_tools.py`는 도구 이름 집합을 직접 안 박아뒀지만, 도구 개수가 바뀌지 않으므로 수정할 곳이 없다. 확인만 한다.

Run: `uv run pytest tests/unit/test_chat_tools.py -v`
Expected: PASS (전부)

- [ ] **Step 7: 새 테스트가 통과하는지 본다**

Run: `uv run pytest tests/unit/test_linear_tools.py -v`
Expected: PASS (2개)

- [ ] **Step 8: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py src/heymoa_ai/infrastructure/chat/tools/registry.py tests/unit/test_linear_tools.py
git commit -m "feat(chat): Linear 팀 옵션 단일 조회 도구 추가"
```

---

### Task 2: `search_issues`가 UUID와 현재 라벨을 돌려준다

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py` (`SEARCH_QUERY`, `build_linear_search_issues`)
- Test: `tests/unit/test_linear_tools.py` (추가)

**Interfaces:**
- Consumes: Task 1이 만든 `_runtime()`, `_deps()`.
- Produces: `linear_search_issues`의 반환 문자열에 `· id: <UUID>`와 `· 라벨: <이름>(id: <id>)` 조각이 들어간다. Task 4의 `update_issue`가 이 UUID를 받는다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_linear_tools.py` 끝에 붙인다.

```python
SEARCH_BODY: dict[str, Any] = {
    "data": {
        "issueSearch": {
            "nodes": [
                {
                    "id": "6deed810-feda-4d43-aca7-dfcdabb4d400",
                    "identifier": "APP-249",
                    "title": "루프백 전사 조사",
                    "state": {"name": "In Progress"},
                    "url": "https://linear.app/minswon/issue/APP-249",
                    "labels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}]},
                }
            ]
        }
    }
}


async def test_검색이_uuid와_현재_라벨을_같이_돌려준다() -> None:
    """**`issueUpdate(id:)`가 UUID를 받는지 identifier를 받는지 스키마가 안 알려줍니다.**

    확실한 쪽(UUID)을 확보해 둡니다. 라벨은 `labelIds`가 교체 시맨틱이라 모델이 합칠
    재료로 필요합니다 — 현재 라벨을 모르면 새 라벨만 보내서 기존 라벨이 지워집니다.
    """
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_search_issues

    sent: list[dict[str, Any]] = []
    tool = build_linear_search_issues(_deps(SEARCH_BODY, sent))

    result = await tool.coroutine(term="루프백", runtime=_runtime())

    assert "6deed810-feda-4d43-aca7-dfcdabb4d400" in result
    assert "heymoa-ai" in result
    assert "APP-249" in result


async def test_라벨이_없으면_없음으로_적는다() -> None:
    """빈 목록을 그냥 빼면 모델이 "못 읽은 것"과 "없는 것"을 구분하지 못합니다."""
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_search_issues

    body = json.loads(json.dumps(SEARCH_BODY))
    body["data"]["issueSearch"]["nodes"][0]["labels"] = {"nodes": []}
    tool = build_linear_search_issues(_deps(body, []))

    result = await tool.coroutine(term="루프백", runtime=_runtime())

    assert "라벨: 없음" in result
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -k 검색 -v`
Expected: FAIL — 반환 문자열에 UUID가 없다 (`assert ... in result`)

- [ ] **Step 3: 쿼리에 필드를 더한다**

`SEARCH_QUERY`를 바꾼다.

```python
SEARCH_QUERY = """
query Search($term: String!) {
  issueSearch(filter: {title: {containsIgnoreCase: $term}}, first: 10) {
    nodes {
      id
      identifier
      title
      state { name }
      url
      labels(first: 20) { nodes { id name } }
    }
  }
}
"""
```

- [ ] **Step 4: 포맷 헬퍼와 반환을 고친다**

`_linear_data` 아래에 헬퍼를 더한다.

```python
def _label_text(node: dict[str, Any]) -> str:
    """`labelIds`가 교체 시맨틱이라 모델이 **전체 목록**을 다시 보내야 합니다.

    그래서 이름만이 아니라 id까지 같이 보여줍니다. id가 없으면 모델이 라벨을 유지하려고
    이름을 그대로 보내고, Linear가 그것을 거절합니다.
    """
    nodes = (node.get("labels") or {}).get("nodes", [])
    if not nodes:
        return "없음"
    return ", ".join(f"{n['name']}(id: {n['id']})" for n in nodes)
```

`build_linear_search_issues`의 반환을 바꾼다.

```python
        return "\n".join(
            f"- {n['identifier']} {n['title']} ({n['state']['name']}) {n['url']}"
            f" · id: {n['id']} · 라벨: {_label_text(n)}"
            for n in nodes
        )
```

docstring도 바꾼다.

```python
        """Linear 이슈를 제목으로 찾습니다.

        이슈를 고치기 전에 이 도구로 `issue_id`(UUID)와 **현재 라벨**을 확인합니다.
        라벨을 바꿀 때 현재 라벨을 빠뜨리면 지워집니다.
        """
```

- [ ] **Step 5: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -v`
Expected: PASS (4개)

- [ ] **Step 6: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py tests/unit/test_linear_tools.py
git commit -m "feat(chat): 이슈 검색 결과에 UUID와 현재 라벨 추가"
```

---

### Task 3: `create_issue` 필드 확장

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py` (`CREATE_MUTATION`, `build_linear_create_issue`)
- Test: `tests/unit/test_linear_tools.py` (추가)

**Interfaces:**
- Consumes: Task 1이 만든 `_runtime()`, `_deps()`. `assignee_id`·`state_id`·`label_ids`는 `linear_list_team_options`가 준 값이다.
- Produces: `linear_create_issue(team_id, title, runtime, description="", project_id="", assignee_id="", priority=0, label_ids=None, state_id="", due_date="")`.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_linear_tools.py` 끝에 붙인다.

```python
CREATE_BODY: dict[str, Any] = {
    "data": {"issueCreate": {"issue": {"identifier": "APP-300", "url": "https://linear.app/x"}}}
}


async def test_생성이_지정한_필드를_전부_싣는다() -> None:
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_create_issue

    sent: list[dict[str, Any]] = []
    tool = build_linear_create_issue(_deps(CREATE_BODY, sent))

    await tool.coroutine(
        team_id="T1",
        title="제목",
        runtime=_runtime(),
        assignee_id="U1",
        priority=2,
        label_ids=["L1", "L2"],
        due_date="2026-08-03",
        state_id="S1",
    )

    assert sent[0]["variables"] == {
        "teamId": "T1",
        "projectId": None,
        "title": "제목",
        "description": "",
        "assigneeId": "U1",
        "priority": 2,
        "labelIds": ["L1", "L2"],
        "stateId": "S1",
        "dueDate": "2026-08-03",
    }


async def test_안_준_값은_빈_문자열이_아니라_null로_나간다() -> None:
    """**빈 문자열을 그대로 보내면 Linear가 없는 대상으로 읽고 거절합니다.**

    `project_id`에서 이미 밟은 함정입니다. 새로 더한 다섯 인자가 같은 함정을 반복하지
    않는지 봅니다. `priority`는 0이 "없음"이라 0도 `null`로 보냅니다.
    """
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_create_issue

    sent: list[dict[str, Any]] = []
    tool = build_linear_create_issue(_deps(CREATE_BODY, sent))

    await tool.coroutine(team_id="T1", title="제목", runtime=_runtime())

    variables = sent[0]["variables"]
    for key in ("projectId", "assigneeId", "priority", "labelIds", "stateId", "dueDate"):
        assert variables[key] is None, f"{key}가 빈 값으로 나갑니다"
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -k 생성 -v`
Expected: FAIL — `TypeError: ... got an unexpected keyword argument 'assignee_id'`

- [ ] **Step 3: 뮤테이션을 넓힌다**

```python
CREATE_MUTATION = """
mutation Create(
  $teamId: String!, $projectId: String, $title: String!, $description: String,
  $assigneeId: String, $priority: Int, $labelIds: [String!], $stateId: String,
  $dueDate: TimelessDate
) {
  issueCreate(input: {
    teamId: $teamId, projectId: $projectId, title: $title, description: $description,
    assigneeId: $assigneeId, priority: $priority, labelIds: $labelIds, stateId: $stateId,
    dueDate: $dueDate
  }) {
    issue { identifier url }
  }
}
"""
```

- [ ] **Step 4: 도구 인자와 변수를 넓힌다**

`build_linear_create_issue` 안쪽을 바꾼다.

```python
    @tool("linear_create_issue")
    async def linear_create_issue(
        team_id: str,
        title: str,
        runtime: ToolRuntime[ChatContext],
        description: str = "",
        project_id: str = "",
        assignee_id: str = "",
        priority: int = 0,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str = "",
    ) -> str:
        """Linear 이슈를 만듭니다. **승인이 필요한 도구입니다.**

        `team_id`는 `linear_list_teams`에서, 나머지 id는 전부
        `linear_list_team_options` 결과에서 고릅니다. 프로젝트가 하나면 그것을 붙이고,
        여럿이면 사용자에게 이름으로 물어봅니다. 프로젝트 없이 만들어도 됩니다.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        `due_date`는 `2026-08-03` 형식입니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {
                "query": CREATE_MUTATION,
                "variables": {
                    "teamId": team_id,
                    # 빈 문자열을 그대로 보내면 Linear가 없는 대상으로 읽고 거절합니다.
                    "projectId": project_id or None,
                    "title": title,
                    "description": description,
                    "assigneeId": assignee_id or None,
                    # 0은 Linear에서도 "없음"이라 안 보내는 것과 같습니다.
                    "priority": priority or None,
                    "labelIds": label_ids or None,
                    "stateId": state_id or None,
                    "dueDate": due_date or None,
                },
            },
        )
```

아래(`if isinstance(body, str):` 이후)는 그대로 둔다.

- [ ] **Step 5: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -v`
Expected: PASS (6개)

- [ ] **Step 6: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py tests/unit/test_linear_tools.py
git commit -m "feat(chat): 이슈 생성에 담당자·우선순위·라벨·마감일·상태 추가"
```

---

### Task 4: `update_issue` 신규 쓰기 도구

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py` (`UPDATE_MUTATION`, `build_linear_update_issue`, `__all__`)
- Modify: `src/heymoa_ai/infrastructure/chat/tools/registry.py` (import, `TOOLS`)
- Modify: `tests/unit/test_chat_tools.py:155`
- Test: `tests/unit/test_linear_tools.py` (추가)

**Interfaces:**
- Consumes: Task 2가 확보한 UUID, Task 1의 `linear_list_team_options` id들, Task 1이 만든 테스트 헬퍼.
- Produces: `linear_update_issue(issue_id, runtime, assignee_id="", priority=0, label_ids=None, state_id="", due_date="", project_id="")`. `ToolSpec(name="linear.update_issue", kind="write", credential="linear")`.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

가장 중요한 단정은 **안 준 필드가 GraphQL variables에서 빠지는 것**이다. `null`로 보내면 Linear가 "지워라"로 읽어 담당자를 붙이려다 프로젝트를 떼게 된다. 생성과 정반대다.

`tests/unit/test_linear_tools.py` 끝에 붙인다.

```python
UPDATE_BODY: dict[str, Any] = {
    "data": {"issueUpdate": {"issue": {"identifier": "APP-249", "url": "https://linear.app/y"}}}
}


async def test_수정이_안_준_필드를_아예_안_보낸다() -> None:
    """**생성과 정반대입니다.** `null`을 보내면 Linear가 "지워라"로 읽습니다.

    담당자만 붙이려는 요청에 `projectId: null`이 실리면 이슈가 프로젝트에서 떨어집니다.
    GraphQL은 변수에 값을 안 주면 입력 객체에서 그 필드를 아예 뺍니다 — 그래서 `None`을
    넣는 게 아니라 **키를 안 넣습니다.**
    """
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_update_issue

    sent: list[dict[str, Any]] = []
    tool = build_linear_update_issue(_deps(UPDATE_BODY, sent))

    await tool.coroutine(issue_id="6deed810", runtime=_runtime(), assignee_id="U1")

    assert sent[0]["variables"] == {"id": "6deed810", "assigneeId": "U1"}


async def test_수정이_준_필드는_전부_싣는다() -> None:
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_update_issue

    sent: list[dict[str, Any]] = []
    tool = build_linear_update_issue(_deps(UPDATE_BODY, sent))

    await tool.coroutine(
        issue_id="6deed810",
        runtime=_runtime(),
        assignee_id="U1",
        priority=2,
        label_ids=["L1", "L2"],
        state_id="S1",
        due_date="2026-08-03",
        project_id="P1",
    )

    assert sent[0]["variables"] == {
        "id": "6deed810",
        "assigneeId": "U1",
        "priority": 2,
        "labelIds": ["L1", "L2"],
        "stateId": "S1",
        "dueDate": "2026-08-03",
        "projectId": "P1",
    }


async def test_바꿀_게_없으면_호출하지_않는다() -> None:
    """빈 `issueUpdate`는 Linear에 왕복만 하고 아무것도 안 바꿉니다. 승인까지 받은 뒤라
    사용자에게는 "됐다"로 보입니다."""
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_update_issue

    sent: list[dict[str, Any]] = []
    tool = build_linear_update_issue(_deps(UPDATE_BODY, sent))

    result = await tool.coroutine(issue_id="6deed810", runtime=_runtime())

    assert sent == []
    assert "바꿀 내용" in result


async def test_수정이_빈_결과를_실패로_돌린다() -> None:
    """`errors` 없이 `issue`가 비는 경우입니다. 성공 문자열로 나가면 `_finished`가
    성공으로 셉니다."""
    from heymoa_ai.infrastructure.chat.tools.external import build_linear_update_issue
    from heymoa_ai.infrastructure.chat.tools.external import strip_error_mark

    tool = build_linear_update_issue(_deps({"data": {"issueUpdate": {"issue": None}}}, []))

    result = await tool.coroutine(issue_id="6deed810", runtime=_runtime(), assignee_id="U1")

    failed, _ = strip_error_mark(result)
    assert failed
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_linear_tools.py -k 수정 -v`
Expected: FAIL — `ImportError: cannot import name 'build_linear_update_issue'`

- [ ] **Step 3: 뮤테이션을 더한다**

`CREATE_MUTATION` 아래에 넣는다.

```python
UPDATE_MUTATION = """
mutation Update(
  $id: String!, $assigneeId: String, $priority: Int, $labelIds: [String!],
  $stateId: String, $dueDate: TimelessDate, $projectId: String
) {
  issueUpdate(id: $id, input: {
    assigneeId: $assigneeId, priority: $priority, labelIds: $labelIds,
    stateId: $stateId, dueDate: $dueDate, projectId: $projectId
  }) {
    issue { identifier url }
  }
}
"""
```

- [ ] **Step 4: 도구를 더한다**

`build_linear_create_issue` 아래에 넣는다.

```python
def build_linear_update_issue(deps: ChatDeps) -> BaseTool:
    @tool("linear_update_issue")
    async def linear_update_issue(
        issue_id: str,
        runtime: ToolRuntime[ChatContext],
        assignee_id: str = "",
        priority: int = 0,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str = "",
        project_id: str = "",
    ) -> str:
        """Linear 이슈를 고칩니다. **승인이 필요한 도구입니다.**

        `issue_id`는 `linear_search_issues` 결과의 `id`(UUID)입니다. 나머지 id는
        `linear_list_team_options` 결과에서 고릅니다. 안 넘긴 값은 그대로 둡니다.

        **`label_ids`는 전체 목록입니다.** 라벨 하나를 더하려면 `linear_search_issues`가
        보여준 현재 라벨 id를 전부 담고 새 id를 더해서 보냅니다. 새 id만 보내면
        기존 라벨이 지워집니다.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        `due_date`는 `2026-08-03` 형식입니다.
        """
        # **키를 빼는 것과 null을 넣는 것이 다릅니다.** GraphQL은 변수에 값이 없으면
        # 입력 객체에서 그 필드를 빼지만, null을 주면 "지워라"가 됩니다.
        variables: dict[str, Any] = {"id": issue_id}
        for key, value in (
            ("assigneeId", assignee_id),
            ("priority", priority),
            ("labelIds", label_ids),
            ("stateId", state_id),
            ("dueDate", due_date),
            ("projectId", project_id),
        ):
            if value:
                variables[key] = value
        if len(variables) == 1:
            return tool_error("바꿀 내용이 없습니다. 무엇을 바꿀지 알려 주세요.")

        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": UPDATE_MUTATION, "variables": variables},
        )
        if isinstance(body, str):
            return body
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        issue = data.get("issueUpdate", {}).get("issue")
        if not issue:
            return tool_error("이슈를 수정하지 못했습니다.")
        return f"{issue['identifier']} 이슈를 수정했습니다: {issue['url']}"

    return linear_update_issue
```

`__all__`에 `"build_linear_update_issue"`를 알파벳 순서에 맞게 더한다.

- [ ] **Step 5: 레지스트리에 등록한다**

`registry.py`의 import에 `build_linear_update_issue`를 더하고, `TOOLS`의 `linear.create_issue` 다음에 넣는다.

```python
    ToolSpec(
        name="linear.update_issue",
        kind="write",
        credential="linear",
        build=build_linear_update_issue,
    ),
```

`kind="write"`가 요점이다. `WRITE_TOOLS`가 `kind`에서 파생되므로 승인 게이트 코드는 안 건드린다.

- [ ] **Step 6: 게이트 단정을 갱신한다**

`tests/unit/test_chat_tools.py:155`를 바꾼다.

```python
    assert WRITE_TOOLS == {
        "linear_create_issue",
        "linear_update_issue",
        "github_create_issue",
    }
```

- [ ] **Step 7: 전부 통과하는지 본다**

Run: `uv run pytest tests/unit -v`
Expected: PASS (전부. `test_linear_tools.py` 10개 포함)

- [ ] **Step 8: 승인 게이트가 실제로 걸리는지 본다**

`tests/integration/test_tool_approval.py`는 `linear_create_issue`로 게이트를 검증한다. `update_issue`도 같은 경로를 타는지 확인만 한다 — 새 테스트를 쓰지 않는다. `WRITE_TOOLS`가 `kind` 파생이고 Step 6이 그것을 단정하므로 이중으로 쓸 필요가 없다.

Run: `uv run pytest tests/integration/test_tool_approval.py -v`
Expected: PASS (전부)

- [ ] **Step 9: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py src/heymoa_ai/infrastructure/chat/tools/registry.py tests/unit/test_linear_tools.py tests/unit/test_chat_tools.py
git commit -m "feat(chat): Linear 이슈 수정 도구 추가"
```

---

### Task 5: 검사 넷과 두 번째 실행

**Files:** 없음 (검사만)

- [ ] **Step 1: 린트**

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!`

- [ ] **Step 2: 타입**

Run: `uv run mypy`
Expected: `Success: no issues found`

- [ ] **Step 3: 레이어 의존 방향**

Run: `uv run lint-imports --cache-dir .cache/import-linter`
Expected: `Contracts: N kept, 0 broken.`

- [ ] **Step 4: 전체 테스트 — 첫 번째**

**사전 실패 3건이 있다.** `tests/unit/test_contract_parity.py`의 세 건은 `../docs`가 이 머신에서 git 저장소가 아니라 실패한다(`git show origin/main:...`이 죽는다). 우리 변경과 무관하고 브랜치를 파기 전부터 그랬다 — 기준선은 `213 passed, 3 failed`였다. 이 셋 말고 실패가 생기면 그것이 우리 것이다.

Run: `uv run pytest`
Expected: `test_contract_parity.py` 3건만 실패, 나머지 전부 통과

- [ ] **Step 5: 전체 테스트 — 두 번째**

같은 `TEST_DATABASE_URL`을 재사용하면 지난 실행이 남긴 행 때문에 두 번째부터 깨지는 것이 있다. 한 번만 돌리면 못 본다.

Run: `uv run pytest`
Expected: 첫 번째와 같은 결과 (`test_contract_parity.py` 3건만 실패)

- [ ] **Step 6: 프롬프트를 안 고쳤는지 확인**

이 계획은 docstring만 고치고 Langfuse 프롬프트는 안 건드린다. `pytest -m eval`은 돌리지 않는다 (과금된다). `git diff dev --stat`에 `prompts` 관련 파일이 없는지 확인한다.

Run: `git diff dev --stat`
Expected: `external.py`, `registry.py`, `test_linear_tools.py`, `test_chat_tools.py`, `docs/issues/APP-253-*` 만 나온다

---

## 자체 점검

**spec 대조.** spec의 다섯 덩어리가 각각 어느 Task인지: 도구 배치 → Task 1·4, 흐름(검색이 id·라벨을 준다) → Task 2, 생성 필드 → Task 3, 오류 처리 → Task 4 Step 4(빈 결과 `tool_error`), 테스트 표 여섯 줄 → Task 1 Step 1(전역 라벨), Task 3 Step 1(필드·null), Task 4 Step 1(승인 전 0회는 Step 6의 `WRITE_TOOLS` 단정으로 대체), Task 4 Step 6(`WRITE_TOOLS`). `contract_name` 단정은 기존 테스트가 `linear_create_issue`로 이미 덮는다.

**spec에 없는데 계획에 있는 것.** Task 4의 "바꿀 게 없으면 호출하지 않는다"와 Task 2의 "라벨 없으면 없음". 둘 다 구현하다 보면 정해야 하는 값이라 계획에서 정했다. spec을 고칠 만큼은 아니다.

**타입 일관성.** `label_ids: list[str] | None`은 Task 3·4에서 같다. `issue_id`는 Task 2가 문자열로 노출하고 Task 4가 문자열로 받는다. `_deps(body, sent)` 시그니처는 Task 1이 정의하고 2~4가 같은 형태로 부른다.

## 안 하는 것

`estimate`·`parentId`·`cycle`, GitHub 쪽 같은 확장, MCP 어댑터 전환. 근거는 [`spec.md`](spec.md)의 "일부러 안 하는 것"에 있다.
