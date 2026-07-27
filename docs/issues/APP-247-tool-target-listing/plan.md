# APP-247 대상 조회 도구 구현 계획

> **에이전트 작업자에게:** 이 계획은 `superpowers:subagent-driven-development`(권장) 또는
> `superpowers:executing-plans`로 task 단위로 실행한다. 단계는 체크박스(`- [ ]`)로 추적한다.

**목표:** 챗봇이 Linear 팀·프로젝트와 GitHub 레포를 스스로 조회해서, 사용자에게 UUID나
`owner/name`을 되묻지 않고 이슈를 만든다.

**접근:** `external.py`에 조회 도구 3개를 더하고 `registry.py`의 `TOOLS`에 등록한다.
순서는 코드가 강제하지 않고 docstring이 유도한다. 배선은 기존 `tools_for()`·`WRITE_TOOLS`가
`TOOLS`에서 파생하므로 새로 할 것이 없다.

**기술 스택:** Python 3.12 · LangChain `@tool` · httpx · pytest

## 전역 제약

- 스펙: [`spec.md`](spec.md). 여기와 어긋나면 스펙이 정본이다
- **문체** — 코드 주석·docstring·사용자에게 보이는 문자열은 **존댓말**. `docs/`의 산문은 평어
- **식별자는 영어만** (파일명·함수명·브랜치명). 문서 본문·커밋 메시지는 한글
- **커밋 제목은 명사형으로 끝낸다.** `feat: … 도구 추가`(O), `… 추가합니다`(X)
- 레이어: 전부 `infrastructure/chat/tools` 안. `uv run lint-imports`가 의존 방향을 강제한다
- mypy는 strict다. 반환·인자에 전부 타입을 단다
- **LangChain·LangGraph API를 기억으로 쓰지 않는다.** 확실하지 않으면 context7으로 문서를 당긴다
- 도구 실패는 예외를 올리지 않고 `tool_error(...)` 문자열로 돌려준다. 예외를 올리면
  `ToolNode`가 다시 던져서 턴이 죽는다

## 테스트를 어디에 두나

이 레포는 **외부 도구의 동작을 통합 테스트에서 본다.** `tests/integration/test_tool_approval.py`가
실제 앱·실제 checkpointer·`MockTransport` 대역으로 Linear·GitHub 호출을 검증하고 있고,
단위 테스트(`tests/unit/test_chat_tools.py`)는 **바인딩 스키마와 레지스트리 규칙만** 본다.

도구 함수는 `runtime: ToolRuntime[ChatContext]`를 받아 그래프가 주입해야 실행되므로,
동작 검증은 그래프를 태우는 통합 쪽이 맞다. 이 계획도 그 배치를 따른다.

- **단위** — 레지스트리·바인딩 규칙 (`tests/unit/test_chat_tools.py`)
- **통합** — 도구가 실제로 호출하는 URL·본문, 승인 게이트, 조회→생성 순서
  (`tests/integration/test_tool_approval.py`)

통합 테스트는 Postgres 컨테이너를 쓴다. Docker가 떠 있어야 하고, `TEST_DATABASE_URL`이
있으면 그것을 재사용한다.

---

### Task 1: `linear_list_teams` — 팀 목록 조회

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py`
- Modify: `src/heymoa_ai/infrastructure/chat/tools/registry.py`
- Test: `tests/integration/test_tool_approval.py`

**Interfaces:**
- Consumes: 기존 `_post`, `_token`, `LINEAR_API`, `ChatDeps`
- Produces: `build_linear_list_teams(deps: ChatDeps) -> BaseTool` — 모델에게 보이는 이름은
  `linear_list_teams`, 계약 이름은 `linear.list_teams`

- [ ] **Step 1: 대역이 GraphQL 요청을 구분하게 만든다**

`tests/integration/test_tool_approval.py`의 `_External`을 고친다. 지금은 URL만 기록하고
언제나 `issueCreate` 응답을 돌려주는데, 팀 조회와 이슈 생성이 같은 엔드포인트(GraphQL)로
가므로 **본문을 봐야 한다.**

```python
class _External:
    """Linear·GitHub 대역. **호출 횟수가 이 파일의 핵심 assert입니다.**"""

    def __init__(self, status: int = 200) -> None:
        self.calls: list[str] = []
        self.auth: list[str] = []
        self.bodies: list[dict[str, Any]] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        self.auth.append(request.headers.get("Authorization", ""))
        if self.status != 200:
            return httpx.Response(self.status, json={})
        body: dict[str, Any] = json.loads(request.content or b"{}")
        self.bodies.append(body)
        query = str(body.get("query", ""))
        if "teams" in query:
            return httpx.Response(
                200,
                json={"data": {"teams": {"nodes": [{"id": "T1", "key": "APP", "name": "App"}]}}},
            )
        return httpx.Response(
            200,
            json={"data": {"issueCreate": {"issue": {"identifier": "APP-1", "url": "http://x/1"}}}},
        )
```

- [ ] **Step 2: 실패하는 테스트를 쓴다**

같은 파일 맨 아래에 추가한다. 조회 도구는 승인 없이 실행되고, 그 결과가 다음 프롬프트에
실려야 "조회 → 생성"이 이어진 것이다.

```python
def _listing_then_creating_model() -> ScriptedChatModel:
    """조회 도구를 먼저 부르고, 그 결과의 id로 이슈를 만드는 대본입니다."""
    return ScriptedChatModel(
        replies=[
            AIMessage(content="", tool_calls=[ToolCall(name="linear_list_teams", args={}, id="l1")]),
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear_create_issue",
                        args={"team_id": "T1", "title": "배포 스크립트 수정"},
                        id="c1",
                    )
                ],
            ),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_팀_조회는_승인_없이_실행되고_생성으로_이어진다(approval_db: str) -> None:
    """**팀 id를 사용자에게 되묻지 않는 경로입니다.**

    조회 도구가 승인 게이트에 걸리면 여기서 멈추고, 결과가 프롬프트에 안 실리면
    모델이 team_id를 지어냅니다.
    """
    external = _External()
    app = _app(approval_db, _listing_then_creating_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision="APPROVED")

    model: ScriptedChatModel = app.state.chat_model_override
    assert "App" in "".join(str(m.content) for m in model.prompts[1]), "팀 목록이 프롬프트에 없습니다"
    assert any(e["event"] == "tool_approval_request" for e in events), "생성은 여전히 승인 대상입니다"
    assert events[-1]["event"] == "message_end"
```

- [ ] **Step 3: 테스트가 실패하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py::test_팀_조회는_승인_없이_실행되고_생성으로_이어진다 -v
```

기대: FAIL. 모델이 `linear_list_teams`를 부르는데 그런 도구가 없어서 `ToolNode`가 실행하지
못한다.

- [ ] **Step 4: 도구를 만든다**

`external.py`의 `SEARCH_QUERY` 위에 쿼리를 더한다.

```python
TEAMS_QUERY = """
query Teams {
  teams(first: 50) { nodes { id key name } }
}
"""
```

`build_linear_search_issues` 위에 도구를 더한다.

```python
def build_linear_list_teams(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_teams")
    async def linear_list_teams(runtime: ToolRuntime[ChatContext]) -> str:
        """Linear 팀 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `team_id`를 고릅니다. 팀이 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": TEAMS_QUERY},
        )
        if isinstance(body, str):
            return body
        nodes = body.get("data", {}).get("teams", {}).get("nodes", [])
        if not nodes:
            return "연동된 Linear 워크스페이스에 팀이 없습니다."
        return "\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in nodes)

    return linear_list_teams
```

`__all__`에 `"build_linear_list_teams"`를 알파벳 순서에 맞게 더한다.

- [ ] **Step 5: 레지스트리에 등록한다**

`registry.py`의 import에 `build_linear_list_teams`를 더하고, `TOOLS`의 Linear 항목 앞에
한 줄을 넣는다.

```python
    ToolSpec(
        name="linear.list_teams",
        kind="read",
        credential="linear",
        build=build_linear_list_teams,
    ),
```

- [ ] **Step 6: 테스트가 통과하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py -v
```

기대: 새 테스트를 포함해 전부 PASS. 기존 테스트가 깨지면 `_External` 변경이 원인이므로
그쪽을 먼저 본다.

- [ ] **Step 7: 단위 테스트가 여전히 통과하는지 확인한다**

```bash
uv run pytest tests/unit/test_chat_tools.py -v
```

기대: PASS. `test_모든_도구의_실제_이름이_선언과_같다`가 새 도구의 `@tool` 이름과
`ToolSpec.name`이 짝을 이루는지 자동으로 본다.

- [ ] **Step 8: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py \
        src/heymoa_ai/infrastructure/chat/tools/registry.py \
        tests/integration/test_tool_approval.py
git commit -m "feat: Linear 팀 목록 조회 도구 추가"
```

---

### Task 2: `linear_list_projects` — 프로젝트 목록 조회

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py`
- Modify: `src/heymoa_ai/infrastructure/chat/tools/registry.py`
- Test: `tests/integration/test_tool_approval.py`

**Interfaces:**
- Consumes: Task 1의 `TEAMS_QUERY` 패턴, 기존 `_post`·`_token`
- Produces: `build_linear_list_projects(deps: ChatDeps) -> BaseTool` — 모델 이름
  `linear_list_projects`, 계약 이름 `linear.list_projects`. 인자는 `team_id: str`

- [ ] **Step 1: 대역에 프로젝트 응답을 더한다**

`_External.__call__`의 분기에 한 줄을 넣는다. `teams` 분기보다 **먼저** 와야 한다 —
프로젝트 쿼리 문자열에도 `team`이 들어 있어서 순서가 바뀌면 팀 응답이 나간다.

```python
        query = str(body.get("query", ""))
        if "projects" in query:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "team": {
                            "projects": {
                                "nodes": [{"id": "P1", "name": "HeyMoa MVP 개발", "state": "started"}]
                            }
                        }
                    }
                },
            )
        if "teams" in query:
            ...
```

- [ ] **Step 2: 실패하는 테스트를 쓴다**

```python
def _listing_projects_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="linear_list_projects", args={"team_id": "T1"}, id="p1")],
            ),
            AIMessage(content="HeyMoa MVP 개발 프로젝트가 있습니다"),
        ],
        prompts=[],
    )


async def test_프로젝트_조회는_승인_없이_실행된다(approval_db: str) -> None:
    """프로젝트도 팀과 같은 규칙입니다 — 하나면 자동, 여럿이면 이름으로 묻습니다."""
    external = _External()
    app = _app(approval_db, _listing_projects_model(), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    assert "HeyMoa MVP 개발" in "".join(str(m.content) for m in model.prompts[1])
    assert not any(e["event"] == "tool_approval_request" for e in events), "조회는 승인 대상이 아닙니다"
    assert events[-1]["event"] == "message_end"
```

- [ ] **Step 3: 테스트가 실패하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py::test_프로젝트_조회는_승인_없이_실행된다 -v
```

기대: FAIL. `linear_list_projects` 도구가 없다.

- [ ] **Step 4: 도구를 만든다**

`external.py`에 쿼리와 도구를 더한다.

```python
PROJECTS_QUERY = """
query Projects($teamId: String!) {
  team(id: $teamId) { projects(first: 50) { nodes { id name state } } }
}
"""
```

```python
def build_linear_list_projects(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_projects")
    async def linear_list_projects(team_id: str, runtime: ToolRuntime[ChatContext]) -> str:
        """팀 하나의 Linear 프로젝트 목록을 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 프로젝트가 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": PROJECTS_QUERY, "variables": {"teamId": team_id}},
        )
        if isinstance(body, str):
            return body
        team = body.get("data", {}).get("team") or {}
        nodes = team.get("projects", {}).get("nodes", [])
        if not nodes:
            return "그 팀에는 프로젝트가 없습니다. 프로젝트 없이 이슈를 만들 수 있습니다."
        return "\n".join(f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in nodes)

    return linear_list_projects
```

`__all__`에 `"build_linear_list_projects"`를 더한다.

- [ ] **Step 5: 레지스트리에 등록한다**

```python
    ToolSpec(
        name="linear.list_projects",
        kind="read",
        credential="linear",
        build=build_linear_list_projects,
    ),
```

- [ ] **Step 6: 테스트가 통과하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py tests/unit/test_chat_tools.py -v
```

기대: 전부 PASS.

- [ ] **Step 7: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py \
        src/heymoa_ai/infrastructure/chat/tools/registry.py \
        tests/integration/test_tool_approval.py
git commit -m "feat: Linear 프로젝트 목록 조회 도구 추가"
```

---

### Task 3: `linear_create_issue`에 `project_id` 싣기

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py`
- Test: `tests/integration/test_tool_approval.py`

**Interfaces:**
- Consumes: Task 2의 `linear_list_projects` 결과 id
- Produces: `linear_create_issue(team_id: str, title: str, runtime, description: str = "",
  project_id: str = "")` — `project_id`가 비면 `projectId: null`로 나간다

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`_External.bodies`에 기록된 실제 GraphQL 변수를 본다.

```python
def _creating_with_project_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="linear_create_issue",
                        args={"team_id": "T1", "project_id": "P1", "title": "배포 스크립트 수정"},
                        id="c1",
                    )
                ],
            ),
            AIMessage(content="APP-1 이슈를 만들었습니다"),
        ],
        prompts=[],
    )


async def test_프로젝트를_지정하면_생성_요청에_실린다(approval_db: str) -> None:
    """`projectId`를 안 실으면 이슈가 팀 백로그에 프로젝트 없이 떨어집니다."""
    external = _External()
    app = _app(approval_db, _creating_with_project_model(), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision="APPROVED")

    created = next(b for b in external.bodies if "issueCreate" in str(b.get("query", "")))
    assert created["variables"]["projectId"] == "P1"
    assert created["variables"]["teamId"] == "T1"


async def test_프로젝트를_안_지정하면_null이_나간다(approval_db: str) -> None:
    """프로젝트 없이 만드는 것은 정상 경로입니다. 빈 문자열이 아니라 null이어야 합니다."""
    external = _External()
    app = _app(approval_db, _creating_model(), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision="APPROVED")

    created = next(b for b in external.bodies if "issueCreate" in str(b.get("query", "")))
    assert created["variables"]["projectId"] is None
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py -k "프로젝트" -v
```

기대: FAIL. `variables`에 `projectId` 키가 없어서 `KeyError`.

- [ ] **Step 3: mutation과 도구를 고친다**

```python
CREATE_MUTATION = """
mutation Create($teamId: String!, $projectId: String, $title: String!, $description: String) {
  issueCreate(input: {teamId: $teamId, projectId: $projectId, title: $title, description: $description}) {
    issue { identifier url }
  }
}
"""
```

```python
def build_linear_create_issue(deps: ChatDeps) -> BaseTool:
    @tool("linear_create_issue")
    async def linear_create_issue(
        team_id: str,
        title: str,
        runtime: ToolRuntime[ChatContext],
        description: str = "",
        project_id: str = "",
    ) -> str:
        """Linear 이슈를 만듭니다. **승인이 필요한 도구입니다.**

        `team_id`는 `linear_list_teams`, `project_id`는 `linear_list_projects` 결과에서
        고릅니다. 프로젝트가 하나면 그것을 붙이고, 여럿이면 사용자에게 이름으로 물어봅니다.
        프로젝트 없이 만들어도 됩니다 — 그때는 `project_id`를 비웁니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {
                "query": CREATE_MUTATION,
                "variables": {
                    "teamId": team_id,
                    # 빈 문자열을 그대로 보내면 Linear가 없는 프로젝트로 읽고 거절합니다.
                    "projectId": project_id or None,
                    "title": title,
                    "description": description,
                },
            },
        )
        if isinstance(body, str):
            return body
        issue = body.get("data", {}).get("issueCreate", {}).get("issue")
        if not issue:
            return tool_error("이슈를 만들지 못했습니다.")
        return f"{issue['identifier']} 이슈를 만들었습니다: {issue['url']}"

    return linear_create_issue
```

- [ ] **Step 4: 테스트가 통과하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py -v
```

기대: 전부 PASS. 특히 기존 `test_승인하면_외부_도구가_정확히_한_번_돕니다`가 그대로
초록이어야 한다 — `project_id`는 선택 인자라 기존 호출을 안 깬다.

- [ ] **Step 5: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py \
        tests/integration/test_tool_approval.py
git commit -m "feat: Linear 이슈 생성에 프로젝트 지정 추가"
```

---

### Task 4: `_get` 헬퍼와 `github_list_repos`

> **이 부분은 리뷰 결과 제거됨.** codex 리뷰 3·4회차 P1 — 빈 조회도, 검색어를 실은 조회도
> 연동자 개인 레포를 공유 checkpoint에 남긴다. `affiliation` 필터로 못 가리는 이유와
> 되돌리는 조건은 [`spec.md`의 "일부러 안 하는 것"](spec.md#일부러-안-하는-것) 참조.
> 아래 스텝은 기록으로만 남기고 실행하지 않았다.

**Files:**
- Modify: `src/heymoa_ai/infrastructure/chat/tools/external.py`
- Modify: `src/heymoa_ai/infrastructure/chat/tools/registry.py`
- Test: `tests/integration/test_tool_approval.py`

**Interfaces:**
- Consumes: 기존 `tool_error`, `GITHUB_API`, `ChatDeps.external_client`
- Produces: `_get(deps, url, headers, params) -> str | list[dict[str, Any]]`,
  `build_github_list_repos(deps: ChatDeps) -> BaseTool` — 모델 이름 `github_list_repos`,
  계약 이름 `github.list_repos`. 인자는 `query: str = ""`

- [ ] **Step 1: 대역이 GitHub GET을 받게 만든다**

`_External.__call__` 맨 앞에 분기를 더한다. GitHub 레포 목록은 GET이라 본문이 없다.

```python
    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        self.auth.append(request.headers.get("Authorization", ""))
        if self.status != 200:
            return httpx.Response(self.status, json={})
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {"full_name": "team-minswon/heymoa-ai"},
                    {"full_name": "team-minswon/heymoa-server"},
                    {"full_name": "wldnjs8022/private-memo"},
                ],
            )
        body: dict[str, Any] = json.loads(request.content or b"{}")
        ...
```

- [ ] **Step 2: 실패하는 테스트를 쓴다**

```python
def _listing_repos_model(query: str) -> ScriptedChatModel:
    return ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[ToolCall(name="github_list_repos", args={"query": query}, id="g1")],
            ),
            AIMessage(content="레포를 확인했습니다"),
        ],
        prompts=[],
    )


async def test_레포_검색어가_목록을_좁힌다(approval_db: str) -> None:
    """`repo` scope라 개인 레포까지 다 나옵니다. 검색어가 그것을 걸러야 합니다."""
    external = _External()
    app = _app(approval_db, _listing_repos_model("heymoa-server"), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "team-minswon/heymoa-server" in tool_output
    assert "private-memo" not in tool_output, "검색어가 목록을 안 좁혔습니다"


async def test_검색어가_없으면_전체를_돌려준다(approval_db: str) -> None:
    """이름을 모를 때도 고를 수 있어야 합니다."""
    external = _External()
    app = _app(approval_db, _listing_repos_model(""), external)

    async with app.router.lifespan_context(app):
        await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    tool_output = "".join(str(m.content) for m in model.prompts[1])
    assert "team-minswon/heymoa-ai" in tool_output
    assert "private-memo" in tool_output
```

**주의:** 이 두 테스트는 `toolCredentials`에 `github`가 있어야 도구가 바인딩된다. `_run`의
요청 본문이 `{"linear": LINEAR_TOKEN}`만 보내고 있으므로 `"github": "github-token"`을
같이 싣도록 `_run`을 고친다. 기존 테스트는 Linear만 쓰므로 영향이 없다.

- [ ] **Step 3: 테스트가 실패하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py -k "레포 or 검색어" -v
```

기대: FAIL. `github_list_repos` 도구가 없다.

- [ ] **Step 4: `_get` 헬퍼를 만든다**

`_post` 바로 아래에 둔다. 401·403 문구와 예외 처리는 `_post`와 같게 유지한다 — 두 곳이
갈라지면 실패 문구가 도구마다 달라진다.

```python
async def _get(
    deps: ChatDeps, url: str, headers: dict[str, str], params: dict[str, str]
) -> str | list[dict[str, Any]]:
    """실패를 문자열로 돌려줍니다 — 예외를 올리면 턴이 죽습니다.

    `_post`와 나뉜 이유는 GitHub 목록만 GET이기 때문입니다. Linear는 GraphQL이라 전부
    POST입니다.
    """
    try:
        async with deps.external_client() as client:
            response = await client.get(url, headers=headers, params=params)
        if response.status_code in (401, 403):
            return tool_error("연동이 만료됐습니다. 워크스페이스 설정에서 다시 연결해 주세요.")
        response.raise_for_status()
        body: list[dict[str, Any]] = response.json()
    except Exception as exc:
        return tool_error(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}")
    return body
```

- [ ] **Step 5: 도구를 만든다**

```python
MAX_REPOS = 20
"""도구 결과는 `ToolMessage`로 checkpoint에 영속화돼서 개수를 막습니다.

**100개를 받아 그중 20개를 돌려줍니다.** 레포가 100개를 넘는 계정에서는 뒤쪽이 검색어로도
안 잡힙니다 — 그때는 GitHub search API로 올립니다.
"""


def build_github_list_repos(deps: ChatDeps) -> BaseTool:
    @tool("github_list_repos")
    async def github_list_repos(runtime: ToolRuntime[ChatContext], query: str = "") -> str:
        """접근 가능한 GitHub 레포 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `repo`(`owner/name`)를 고릅니다. `query`를 주면 이름에
        그 문자열이 든 것만 돌려주고, 비우면 최근에 수정된 순으로 돌려줍니다.
        """
        body = await _get(
            deps,
            f"{GITHUB_API}/user/repos",
            {
                "Authorization": _token(runtime, "github"),
                "Accept": "application/vnd.github+json",
            },
            {"sort": "updated", "per_page": "100"},
        )
        if isinstance(body, str):
            return body
        names = [str(repo["full_name"]) for repo in body]
        if query:
            names = [name for name in names if query.lower() in name.lower()]
        if not names:
            return "그 이름으로 찾은 레포가 없습니다." if query else "접근 가능한 레포가 없습니다."
        return "\n".join(f"- {name}" for name in names[:MAX_REPOS])

    return github_list_repos
```

`__all__`에 `"build_github_list_repos"`를 더한다.

- [ ] **Step 6: 레지스트리에 등록한다**

`github.create_issue` 앞에 넣는다.

```python
    ToolSpec(
        name="github.list_repos",
        kind="read",
        credential="github",
        build=build_github_list_repos,
    ),
```

- [ ] **Step 7: GET 경로의 401이 스트림을 안 끊는지 본다**

`_post`에만 있던 401 규약을 `_get`에도 그대로 넣었으므로 한 번 확인한다. 기존
`test_도구_401은_스트림을_안_끊는다`가 POST 경로를 보고 있고, 이건 GET 경로다.

```python
async def test_레포_조회_401도_스트림을_안_끊는다(approval_db: str) -> None:
    """`_get`이 `_post`와 같은 401 규약을 지켜야 합니다. 예외를 올리면 턴이 죽습니다."""
    external = _External(status=401)
    app = _app(approval_db, _listing_repos_model(""), external)

    async with app.router.lifespan_context(app):
        events = await _run(app, client_timeout=10, decision=None)

    model: ScriptedChatModel = app.state.chat_model_override
    assert "다시 연결해 주세요" in "".join(str(m.content) for m in model.prompts[1])
    assert events[-1]["event"] == "message_end"
    assert not any(e["event"] == "error" for e in events)
```

```bash
uv run pytest tests/integration/test_tool_approval.py -k "401" -v
```

기대: PASS.

- [ ] **Step 8: 테스트가 통과하는지 확인한다**

```bash
uv run pytest tests/integration/test_tool_approval.py tests/unit/test_chat_tools.py -v
```

기대: 전부 PASS.

- [ ] **Step 9: 커밋**

```bash
git add src/heymoa_ai/infrastructure/chat/tools/external.py \
        src/heymoa_ai/infrastructure/chat/tools/registry.py \
        tests/integration/test_tool_approval.py
git commit -m "feat: GitHub 레포 목록 조회 도구와 GET 헬퍼 추가"
```

---

### Task 5: 전체 검증과 수동 확인

**Files:** 없음. 코드는 안 고치고 검증만 한다. 결과는 Linear 이슈 댓글에 남긴다

**Interfaces:**
- Consumes: Task 1~4의 도구 4개
- Produces: 없음 (검증만)

- [ ] **Step 1: 네 검사를 전부 돌린다**

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

기대: 전부 PASS. `ruff format`이 필요하다고 나오면 `uv run ruff format .` 후 다시 돌린다.

- [ ] **Step 2: 미연동 워크스페이스에서 도구가 안 보이는지 확인한다**

```bash
uv run pytest tests/unit/test_chat_tools.py::test_연동이_없으면_내부_도구_셋만_보인다 -v
```

기대: PASS. 이 테스트가 `notes_list`·`notes_read`·`transcripts_search` 셋만 기대하므로,
새 외부 도구가 credential 없이 새면 여기서 빨갛게 된다.

- [ ] **Step 3: 실제 Linear 연동으로 한 번 끝까지 돌린다**

로컬에서 앱을 띄우고 실제 Linear 토큰으로 "이슈 만들어줘"를 한 번 보낸다. 확인할 것:

- team ID를 되묻지 않는다
- 팀이 하나라 질문 없이 진행한다
- 프로젝트가 하나면 자동으로 붙는다
- 승인 카드가 뜨고, 승인하면 이슈가 실제로 생긴다
- 생성된 이슈가 지정한 프로젝트에 붙어 있다

**이 단계가 이 이슈의 핵심 가정("모델이 순서를 밟는다")을 검증하는 유일한 지점이다.**
가짜 모델은 대본대로만 움직여서 순서 판단을 못 본다.

- [ ] **Step 4: 결과를 Linear 이슈에 남긴다**

APP-247 댓글에 위 다섯 항목의 실제 결과를 적는다. 모델이 순서를 못 밟았으면 그 내용을
적고, 스펙의 "되돌리는 조건"대로 Langfuse 프롬프트 보강을 별도 이슈로 만든다.

- [ ] **Step 5: PR을 올린다**

```bash
git push -u origin feat/app-247/tool-target-listing
gh pr create --base dev --title "[APP-247] 외부 도구 대상 조회"
```

PR 본문은 `.github/pull_request_template.md` 구조를 따른다. 담을 것:

- `Closes APP-247`
- 도구 4개 변경(조회 3 + 생성 1)과 각각이 무엇을 없앴는지
- Step 3 수동 확인의 실제 결과 — 무엇을 확인했고 무엇을 못 봤는지 구분해서
- 범위 밖으로 남긴 것: 라벨·담당자 등 부가 필드, 연동 시 기본 대상 저장, GitHub App 전환

**푸시와 PR 생성은 사용자 승인 후에 한다.**
