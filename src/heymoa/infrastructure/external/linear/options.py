"""Linear 팀과 팀 옵션을 조회합니다."""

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
"""팀의 프로젝트·담당자·상태와 전역 라벨을 읽는 질의입니다."""

type TeamOptions = dict[str, list[dict[str, Any]]]
"""프로젝트·담당자·상태·라벨 목록을 종류별로 담습니다."""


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
