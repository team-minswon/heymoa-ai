"""러너가 이슈 본문을 받는 자리입니다.

**이것 하나만 스크립트입니다.** 댓글·상태 전이·검색은 사람과 직군이 Linear MCP로
합니다. 여기 남은 이유는 러너가 셸이라 MCP에 손이 닿지 않기 때문입니다.
받은 본문은 `lib/agent.sh` 가 모든 직군 프롬프트에 실어 보냅니다 — 직군마다 따로
받으면 같은 것을 여러 번 받습니다.

    uv run python -m scripts.linear show APP-351

키는 `.env` 의 LINEAR_API_KEY 를 읽습니다.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv

API_URL = "https://api.linear.app/graphql"

_ISSUES_QUERY = """
query Issues($filter: IssueFilter!) {
  issues(filter: $filter, first: 1, includeArchived: true) {
    nodes {
      id identifier title description priority createdAt
      state { name }
      parent { identifier }
    }
  }
}
"""


@dataclass
class Issue:
    id: str
    identifier: str
    title: str
    description: str
    priority: int
    state: str
    created_at: str
    parent: str = ""
    """부모 이슈 키. 브랜치를 어디서 갈라야 하는지가 여기서 정해집니다."""


class LinearError(RuntimeError):
    """Linear API가 에러를 돌려줬습니다."""


class LinearClient:
    def __init__(self, api_key: str | None = None, transport: httpx.BaseTransport | None = None):
        if api_key is None:
            load_dotenv()
            api_key = os.environ.get("LINEAR_API_KEY", "")
        if not api_key:
            raise LinearError("LINEAR_API_KEY가 없습니다. .env를 확인해 주세요.")
        self._http = httpx.Client(
            transport=transport,
            headers={"Authorization": api_key, "Content-Type": "application/json"},
            timeout=30.0,
        )

    def _gql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        resp = self._http.post(API_URL, json={"query": query, "variables": variables})
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        if data.get("errors"):
            raise LinearError(str(data["errors"]))
        result: dict[str, Any] = data["data"]
        return result

    def show(self, identifier: str) -> Issue:
        team_key, _, number = identifier.partition("-")
        data = self._gql(
            _ISSUES_QUERY,
            {"filter": {"team": {"key": {"eq": team_key}}, "number": {"eq": int(number)}}},
        )
        nodes = data["issues"]["nodes"]
        if not nodes:
            raise LinearError(f"{identifier} 이슈를 찾지 못했습니다.")
        node: dict[str, Any] = nodes[0]
        return Issue(
            id=node["id"],
            identifier=node["identifier"],
            title=node["title"],
            description=node.get("description") or "",
            priority=node["priority"],
            state=node["state"]["name"],
            created_at=node["createdAt"],
            parent=(node.get("parent") or {}).get("identifier") or "",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.linear", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show")
    p.add_argument("identifier")
    args = parser.parse_args(argv)

    issue = LinearClient().show(args.identifier)
    # 첫 줄은 그대로 둡니다. `flow_issue_title` 이 그 줄에서 제목을 떼어 갑니다
    parent = f"parent: {issue.parent}\n" if issue.parent else ""
    print(f"{issue.identifier} [{issue.state}] {issue.title}\n{parent}\n{issue.description}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
