"""외부 도구 — Linear · GitHub.

**SDK를 안 씁니다.** 각 도구가 엔드포인트 하나라 HTTP 한 번이면 끝이고,
SDK를 붙이면 의존성이 둘 늘고 인증 방식이 갈립니다.

**401은 스트림을 안 끊습니다.** 예외를 올리면 `ToolNode`가 다시 던져서 턴이 죽습니다.
문자열로 돌려주면 agent가 실패를 반영해 답을 이어가고, 다음 요청의 새 토큰으로 자연 복구됩니다.
"""

from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = [
    "build_github_create_issue",
    "build_github_list_repos",
    "build_linear_create_issue",
    "build_linear_list_projects",
    "build_linear_list_teams",
    "build_linear_search_issues",
    "strip_error_mark",
    "tool_error",
]

TOOL_ERROR_MARK = "\x00tool-error\x00"
"""도구 실패를 나타내는 접두 마커입니다.

**문자열 접두로 성패를 가리면 안 됩니다** — 실패 문구가 하나 늘 때마다 `_finished`가
놓칩니다(실제로 "이슈를 만들지 못했습니다"가 success로 나갔습니다). 실패는 전부 이 마커를
달고, `_finished`는 마커 하나만 봅니다. 유저에게 보일 땐 `strip_error_mark`로 벗깁니다.
"""


def tool_error(message: str) -> str:
    return f"{TOOL_ERROR_MARK}{message}"


def strip_error_mark(text: str) -> tuple[bool, str]:
    """(실패인가, 표시용 문자열)."""
    if text.startswith(TOOL_ERROR_MARK):
        return True, text[len(TOOL_ERROR_MARK) :]
    return False, text


LINEAR_API = "https://api.linear.app/graphql"
GITHUB_API = "https://api.github.com"

TEAMS_QUERY = """
query Teams {
  teams(first: 50) { nodes { id key name } }
}
"""

PROJECTS_QUERY = """
query Projects($teamId: String!) {
  team(id: $teamId) { projects(first: 50) { nodes { id name state } } }
}
"""

SEARCH_QUERY = """
query Search($term: String!) {
  issueSearch(filter: {title: {containsIgnoreCase: $term}}, first: 10) {
    nodes { identifier title state { name } url }
  }
}
"""

CREATE_MUTATION = """
mutation Create($teamId: String!, $projectId: String, $title: String!, $description: String) {
  issueCreate(input: {teamId: $teamId, projectId: $projectId, title: $title, description: $description}) {
    issue { identifier url }
  }
}
"""


def _token(runtime: ToolRuntime[ChatContext], provider: str) -> str:
    """`toolCredentials`에서 꺼내 `Bearer`를 붙입니다. **모델이 못 정하는 값입니다.**

    **server는 raw access token을 줍니다** (heymoa-server `GetToolAccessTokenHandler` 실측:
    `tokenEncryptor.decrypt(...)` 또는 refresh grant의 `accessToken` — 접두 없음).
    Linear·GitHub 둘 다 OAuth 토큰은 `Authorization: Bearer <token>`을 요구하므로
    여기서 붙입니다. 안 붙이면 **승인까지 받은 이슈 생성이 401로 끝납니다.**
    """
    token = runtime.context.turn.credentials.get(provider, "")
    return f"Bearer {token}" if token else ""


async def _post(
    deps: ChatDeps, url: str, headers: dict[str, str], payload: dict[str, object]
) -> str | dict[str, Any]:
    """실패를 문자열로 돌려줍니다 — 예외를 올리면 턴이 죽습니다."""
    try:
        async with deps.external_client() as client:
            response = await client.post(url, headers=headers, json=payload)
        if response.status_code in (401, 403):
            return tool_error("연동이 만료됐습니다. 워크스페이스 설정에서 다시 연결해 주세요.")
        response.raise_for_status()
        body: dict[str, Any] = response.json()
    except Exception as exc:
        return tool_error(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}")
    return body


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


def _linear_data(body: dict[str, Any]) -> str | dict[str, Any]:
    """GraphQL 응답에서 `errors`를 먼저 보고, 있으면 `tool_error`로 돌려줍니다.

    Linear는 request-level 실패를 `{"errors": [...], "data": null}`로 돌려줍니다.
    `data`를 빈 딕셔너리로 치환하면 "팀이 없습니다" 같은 **거짓 빈 결과**가 나가서,
    `linear_list_teams`는 이슈 생성 흐름을 막고 `linear_list_projects`는 모델이
    프로젝트를 생략하게 만듭니다. `errors`가 있으면 그 내용을 담아 실패로 돌려줍니다.
    """
    errors = body.get("errors")
    if errors:
        detail = "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))
        return tool_error(f"Linear 조회에 실패했습니다: {detail or '알 수 없는 오류'}"[:200])
    return body.get("data") or {}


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
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        nodes = data.get("teams", {}).get("nodes", [])
        if not nodes:
            return "연동된 Linear 워크스페이스에 팀이 없습니다."
        return "\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in nodes)

    return linear_list_teams


def build_linear_list_projects(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_projects")
    async def linear_list_projects(team_id: str, runtime: ToolRuntime[ChatContext]) -> str:
        """팀 하나의 Linear 프로젝트 목록을 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 프로젝트가 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": PROJECTS_QUERY, "variables": {"teamId": team_id}},
        )
        if isinstance(body, str):
            return body
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        team = data.get("team") or {}
        nodes = team.get("projects", {}).get("nodes", [])
        if not nodes:
            return "그 팀에는 프로젝트가 없습니다. 프로젝트 없이 이슈를 만들 수 있습니다."
        return "\n".join(f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in nodes)

    return linear_list_projects


def build_linear_search_issues(deps: ChatDeps) -> BaseTool:
    @tool("linear_search_issues")
    async def linear_search_issues(term: str, runtime: ToolRuntime[ChatContext]) -> str:
        """Linear 이슈를 제목으로 찾습니다."""
        body = await _post(
            deps,
            LINEAR_API,
            {"Authorization": _token(runtime, "linear")},
            {"query": SEARCH_QUERY, "variables": {"term": term}},
        )
        if isinstance(body, str):
            return body
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        nodes = data.get("issueSearch", {}).get("nodes", [])
        if not nodes:
            return "그 제목으로 찾은 이슈가 없습니다."
        return "\n".join(
            f"- {n['identifier']} {n['title']} ({n['state']['name']}) {n['url']}" for n in nodes
        )

    return linear_search_issues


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
        data = _linear_data(body)
        if isinstance(data, str):
            return data
        issue = data.get("issueCreate", {}).get("issue")
        if not issue:
            return tool_error("이슈를 만들지 못했습니다.")
        return f"{issue['identifier']} 이슈를 만들었습니다: {issue['url']}"

    return linear_create_issue


def build_github_create_issue(deps: ChatDeps) -> BaseTool:
    @tool("github_create_issue")
    async def github_create_issue(
        repo: str, title: str, runtime: ToolRuntime[ChatContext], body: str = ""
    ) -> str:
        """GitHub 이슈를 만듭니다. `repo`는 `owner/name` 형식입니다. **승인이 필요한 도구입니다.**"""
        result = await _post(
            deps,
            f"{GITHUB_API}/repos/{repo}/issues",
            {
                "Authorization": _token(runtime, "github"),
                "Accept": "application/vnd.github+json",
            },
            {"title": title, "body": body},
        )
        if isinstance(result, str):
            return result
        return f"이슈 #{result.get('number')}를 만들었습니다: {result.get('html_url')}"

    return github_create_issue


MAX_REPOS = 20
"""도구 결과는 `ToolMessage`로 checkpoint에 영속화돼서 개수를 막습니다.

**100개를 받아 그중 20개를 돌려줍니다.** 레포가 100개를 넘는 계정에서는 뒤쪽이 검색어로도
안 잡힙니다 — 그때는 GitHub search API로 올립니다.
"""


def build_github_list_repos(deps: ChatDeps) -> BaseTool:
    @tool("github_list_repos")
    async def github_list_repos(runtime: ToolRuntime[ChatContext], query: str = "") -> str:
        """접근 가능한 GitHub 레포 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `repo`(`owner/name`)를 고릅니다. `query`를 비우면
        조직 레포만 돌려줍니다 — 연동 토큰은 워크스페이스가 아니라 **연결한 사람 개인의
        것**이라, 빈 조회를 그대로 넘기면 그 사람의 개인 레포 이름이 공유 대화의
        checkpoint에 그대로 남기 때문입니다. `query`를 주면 접근 가능한 전체(개인 레포
        포함)에서 이름으로 찾습니다 — 사용자가 이름을 직접 말한 것은 의도적인 지목이라
        다르게 취급합니다.
        """
        params = {"sort": "updated", "per_page": "100"}
        if not query:
            params["affiliation"] = "organization_member"
        body = await _get(
            deps,
            f"{GITHUB_API}/user/repos",
            {
                "Authorization": _token(runtime, "github"),
                "Accept": "application/vnd.github+json",
            },
            params,
        )
        if isinstance(body, str):
            return body
        names = [str(repo["full_name"]) for repo in body]
        if query:
            names = [name for name in names if query.lower() in name.lower()]
        if not names:
            return (
                "그 이름으로 찾은 레포가 없습니다." if query else "연동된 조직에 레포가 없습니다."
            )
        return "\n".join(f"- {name}" for name in names[:MAX_REPOS])

    return github_list_repos
