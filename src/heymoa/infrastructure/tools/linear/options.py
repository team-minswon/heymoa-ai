"""팀과 팀 옵션 조회. 만들기 사슬의 앞 두 단계입니다.

각 단계가 다음 단계의 인자를 줍니다. 이게 없으면 모델이 id를 지어냅니다.
"""

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.infrastructure.agent.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.linear.client import (
    ToolReturn,
    child,
    execute,
    linear_tool,
    nodes,
)
from heymoa.infrastructure.tools.result import success

__all__ = ["build_list_team_options", "build_list_teams"]

TEAMS_QUERY = """
query Teams {
  teams(first: 50) { nodes { id key name } }
}
"""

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
"""라벨만 루트 `issueLabels`에서 받습니다. `team { labels }`는 전역 라벨을 못 봅니다."""

SECTION_CHARS = 900
"""섹션 하나의 글자 예산입니다. 통짜 상한으로 끝에서 자르면 뒤 섹션(상태·라벨)이
통째로 사라지고, 모델은 빠졌다는 것조차 모릅니다. 넷을 합쳐도 도구 상한 안입니다."""

SECTION_CUT = "- (뒤는 생략했습니다. 여기 없는 것을 찾는다면 사용자에게 이름을 물어봐 주세요)"


def _section(title: str, lines: list[str]) -> str:
    """`[제목]` 아래 예산까지만 싣고, 잘랐으면 그 사실을 섹션 안에 적습니다."""
    kept: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > SECTION_CHARS:
            kept.append(SECTION_CUT)
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join([f"[{title}]", *kept])


def build_list_teams(deps: ToolDeps) -> BaseTool:
    @linear_tool("linear_list_teams")
    async def linear_list_teams(runtime: ToolRuntime[AgentContext]) -> ToolReturn:
        """Linear 팀 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `team_id`를 고릅니다. 팀이 하나면 그것을 쓰고,
        여럿이면 사용자에게 이름으로 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        found = nodes(await execute(deps, runtime, TEAMS_QUERY), "teams")
        if not found:
            return success("연동된 Linear 워크스페이스에 팀이 없습니다.")
        return success("\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in found))

    return linear_list_teams


def build_list_team_options(deps: ToolDeps) -> BaseTool:
    @linear_tool("linear_list_team_options")
    async def linear_list_team_options(
        team_id: str, runtime: ToolRuntime[AgentContext]
    ) -> ToolReturn:
        """팀 하나의 프로젝트·담당자 후보·상태·라벨을 한 번에 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 이슈를 만들거나 고치기 전에
        이 도구로 `project_id`·`assignee_id`·`state_id`·`label_ids`를 고릅니다.
        후보가 하나면 그것을 쓰고, 여럿이면 사용자에게 이름으로 물어봅니다.
        id는 사용자에게 보여주지 않습니다.

        프로젝트는 상태가 함께 나옵니다. `completed`인 프로젝트에는 새 이슈를 넣지 않습니다.

        섹션 끝에 `(뒤는 생략했습니다)`가 있으면 그 목록이 잘린 것입니다. 찾는 이름이
        안 보이면 없다고 단정하지 말고 사용자에게 물어봅니다.
        """
        data = await execute(deps, runtime, TEAM_OPTIONS_QUERY, {"teamId": team_id})
        team = child(data, "team")
        sections = (
            (
                "프로젝트",
                [f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in nodes(team, "projects")],
            ),
            ("담당자", [f"- {n['name']} · id: {n['id']}" for n in nodes(team, "members")]),
            ("상태", [f"- {n['name']} · id: {n['id']}" for n in nodes(team, "states")]),
            ("라벨", [f"- {n['name']} · id: {n['id']}" for n in nodes(data, "issueLabels")]),
        )
        parts = [_section(title, lines) for title, lines in sections if lines]
        if not parts:
            return success("그 팀에서 찾은 항목이 없습니다. 프로젝트·담당자 없이 만들 수 있습니다.")
        return success("\n".join(parts))

    return linear_list_team_options
