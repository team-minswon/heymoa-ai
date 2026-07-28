"""Linear 도구 묶음.

**SDK를 안 씁니다.** 엔드포인트 하나에 GraphQL 한 번이면 끝이고, SDK를 붙이면
의존성이 늘고 인증 방식이 갈립니다.

탐색에서 생성으로 이어지는 사슬입니다. `list_teams` → `list_projects` → `create_issue`.
모델이 id를 지어내지 않게 각 단계가 다음 단계의 인자를 줍니다.
"""

from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.http import FailureError, as_dict, bearer, request
from heymoa_ai.infrastructure.chat.tools.result import failure, success
from heymoa_ai.infrastructure.chat.tools.spec import ToolReturn, ToolSpec
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["SPECS"]

API = "https://api.linear.app/graphql"
CREDENTIAL = "linear"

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


async def _query(
    deps: ChatDeps,
    runtime: ToolRuntime[ChatContext],
    query: str,
    variables: dict[str, object] | None = None,
) -> dict[str, Any]:
    """GraphQL 한 번. `errors`가 있으면 `FailureError`로 올립니다.

    Linear는 request-level 실패를 **200과 함께** `{"errors": [...], "data": null}`로
    돌려줍니다. `data`를 빈 딕셔너리로 치환하면 "팀이 없습니다" 같은 거짓 빈 결과가 나가서,
    `list_teams`는 이슈 생성 흐름을 막고 `list_projects`는 모델이 프로젝트를 생략하게 만듭니다.

    **조회 도구 셋과 `create_issue`가 함께 씁니다.** 그래서 문구를 "조회"로 고정하면
    안 됩니다 — 승인 사이에 프로젝트가 삭제되는 등으로 `issueCreate`가 `errors`를
    돌려주면, 실제로는 생성이 실패한 것인데 사용자에게는 조회 실패로 보입니다.
    """
    payload: dict[str, object] = {"query": query}
    if variables is not None:
        payload["variables"] = variables
    body = as_dict(
        await request(
            deps, "POST", API, headers={"Authorization": bearer(runtime, CREDENTIAL)}, json=payload
        )
    )
    errors = body.get("errors")
    if errors:
        detail = "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))
        raise FailureError(f"Linear 요청에 실패했습니다: {detail or '알 수 없는 오류'}"[:200])
    data: dict[str, Any] = body.get("data") or {}
    return data


def build_list_teams(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_teams", response_format="content_and_artifact")
    async def linear_list_teams(runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """Linear 팀 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `team_id`를 고릅니다. 팀이 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        try:
            data = await _query(deps, runtime, TEAMS_QUERY)
        except FailureError as exc:
            return failure(str(exc))
        nodes = data.get("teams", {}).get("nodes", [])
        if not nodes:
            return success("연동된 Linear 워크스페이스에 팀이 없습니다.")
        return success("\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in nodes))

    return linear_list_teams


def build_list_projects(deps: ChatDeps) -> BaseTool:
    @tool("linear_list_projects", response_format="content_and_artifact")
    async def linear_list_projects(team_id: str, runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """팀 하나의 Linear 프로젝트 목록을 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 프로젝트가 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        try:
            data = await _query(deps, runtime, PROJECTS_QUERY, {"teamId": team_id})
        except FailureError as exc:
            return failure(str(exc))
        nodes = (data.get("team") or {}).get("projects", {}).get("nodes", [])
        if not nodes:
            return success("그 팀에는 프로젝트가 없습니다. 프로젝트 없이 이슈를 만들 수 있습니다.")
        return success("\n".join(f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in nodes))

    return linear_list_projects


def build_search_issues(deps: ChatDeps) -> BaseTool:
    @tool("linear_search_issues", response_format="content_and_artifact")
    async def linear_search_issues(term: str, runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """Linear 이슈를 제목으로 찾습니다."""
        try:
            data = await _query(deps, runtime, SEARCH_QUERY, {"term": term})
        except FailureError as exc:
            return failure(str(exc))
        nodes = data.get("issueSearch", {}).get("nodes", [])
        if not nodes:
            return success("그 제목으로 찾은 이슈가 없습니다.")
        return success(
            "\n".join(
                f"- {n['identifier']} {n['title']} ({n['state']['name']}) {n['url']}" for n in nodes
            )
        )

    return linear_search_issues


def build_create_issue(deps: ChatDeps) -> BaseTool:
    @tool("linear_create_issue", response_format="content_and_artifact")
    async def linear_create_issue(
        team_id: str,
        title: str,
        runtime: ToolRuntime[ChatContext],
        description: str = "",
        project_id: str = "",
    ) -> ToolReturn:
        """Linear 이슈를 만듭니다. **승인이 필요한 도구입니다.**

        `team_id`는 `linear_list_teams`, `project_id`는 `linear_list_projects` 결과에서
        고릅니다. 프로젝트가 하나면 그것을 붙이고, 여럿이면 사용자에게 이름으로 물어봅니다.
        프로젝트 없이 만들어도 됩니다 — 그때는 `project_id`를 비웁니다.
        """
        try:
            data = await _query(
                deps,
                runtime,
                CREATE_MUTATION,
                {
                    "teamId": team_id,
                    # 빈 문자열을 그대로 보내면 Linear가 없는 프로젝트로 읽고 거절합니다.
                    "projectId": project_id or None,
                    "title": title,
                    "description": description,
                },
            )
        except FailureError as exc:
            return failure(str(exc))
        issue = data.get("issueCreate", {}).get("issue")
        if not issue:
            return failure("이슈를 만들지 못했습니다.")
        return success(
            f"{issue['identifier']} 이슈를 만들었습니다: {issue['url']}", url=issue["url"]
        )

    return linear_create_issue


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(name="linear.list_teams", kind="read", credential=CREDENTIAL, build=build_list_teams),
    ToolSpec(
        name="linear.list_projects", kind="read", credential=CREDENTIAL, build=build_list_projects
    ),
    ToolSpec(
        name="linear.search_issues", kind="read", credential=CREDENTIAL, build=build_search_issues
    ),
    ToolSpec(
        name="linear.create_issue", kind="write", credential=CREDENTIAL, build=build_create_issue
    ),
)
