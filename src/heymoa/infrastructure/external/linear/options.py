"""팀과 팀 옵션 조회. 만들기 사슬의 앞 두 단계입니다.

각 단계가 다음 단계의 인자를 줍니다. 이게 없으면 모델이 id를 지어냅니다.
"""

from typing import Any

from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.external.linear.client import child, execute, nodes

__all__ = ["TeamOptions", "list_teams", "team_options"]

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

type TeamOptions = dict[str, list[dict[str, Any]]]
"""프로젝트·담당자·상태·라벨입니다. 어느 것이 비었는지를 렌더가 봐야 해서 합치지 않습니다."""


async def list_teams(transport: Transport, token: str) -> list[dict[str, Any]]:
    return nodes(await execute(transport, token, TEAMS_QUERY), "teams")


async def team_options(transport: Transport, token: str, team_id: str) -> TeamOptions:
    data = await execute(transport, token, TEAM_OPTIONS_QUERY, {"teamId": team_id})
    team = child(data, "team")
    return {
        "projects": nodes(team, "projects"),
        "members": nodes(team, "members"),
        "states": nodes(team, "states"),
        "labels": nodes(data, "issueLabels"),
    }
