"""Linear GraphQL 헬퍼입니다. 워크플로와 세션이 같은 경로로 씁니다.

워크플로에서: `lib/wf.sh` 의 `wf_fetch_issue` 가 `show` 를 부릅니다.
세션에서: `uv run python -m scripts.linear comment APP-151 "<본문>"`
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
query Issues($filter: IssueFilter!, $after: String) {
  issues(filter: $filter, first: 50, after: $after, includeArchived: true) {
    nodes {
      id identifier title description priority createdAt
      state { name }
      team { states { nodes { id name } } }
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""

_UPDATE_MUTATION = """
mutation Update($id: String!, $stateId: String!) {
  issueUpdate(id: $id, input: { stateId: $stateId }) { success }
}
"""

_COMMENT_MUTATION = """
mutation Comment($id: String!, $body: String!) {
  commentCreate(input: { issueId: $id, body: $body }) { success }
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

    @staticmethod
    def _parse(node: dict[str, Any]) -> Issue:
        return Issue(
            id=node["id"],
            identifier=node["identifier"],
            title=node["title"],
            description=node.get("description") or "",
            priority=node["priority"],
            state=node["state"]["name"],
            created_at=node["createdAt"],
        )

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]:
        """Todo 상태만 집습니다 — Backlog는 쿼리 자체가 배제합니다. 50건 넘으면 다음 페이지도 돕니다."""
        issues: list[Issue] = []
        after: str | None = None
        while True:
            data = self._gql(
                _ISSUES_QUERY,
                {
                    "filter": {
                        "labels": {"name": {"eq": label}},
                        "state": {"name": {"eq": "Todo"}},
                    },
                    "after": after,
                },
            )
            page = data["issues"]
            issues.extend(self._parse(n) for n in page["nodes"])
            page_info = page.get("pageInfo", {})
            if not page_info.get("hasNextPage"):
                break
            after = page_info.get("endCursor")
        # priority: 1=Urgent … 4=Low, 0=None은 맨 뒤로
        return sorted(issues, key=lambda i: (i.priority or 5, i.created_at))

    def _resolve(self, identifier: str) -> dict[str, Any]:
        team_key, _, number = identifier.partition("-")
        data = self._gql(
            _ISSUES_QUERY,
            {
                "filter": {
                    "team": {"key": {"eq": team_key}},
                    "number": {"eq": int(number)},
                },
                "after": None,
            },
        )
        nodes = data["issues"]["nodes"]
        if not nodes:
            raise LinearError(f"{identifier} 이슈를 찾지 못했습니다.")
        node: dict[str, Any] = nodes[0]
        return node

    def show(self, identifier: str) -> Issue:
        return self._parse(self._resolve(identifier))

    def set_state(self, identifier: str, state_name: str) -> None:
        node = self._resolve(identifier)
        states = {s["name"]: s["id"] for s in node["team"]["states"]["nodes"]}
        if state_name not in states:
            raise LinearError(f"상태 '{state_name}'가 없습니다. 가능: {sorted(states)}")
        result = self._gql(_UPDATE_MUTATION, {"id": node["id"], "stateId": states[state_name]})
        if not result.get("issueUpdate", {}).get("success"):
            raise LinearError(f"{identifier} 상태 변경에 실패했습니다: {result}")

    def claim(self, identifier: str) -> bool:
        """워커를 띄우기 전에 선점합니다. fresh 상태를 재조회해 Todo가 아니면 `False`
        (다른 run이 잡음), Todo면 In Progress로 전이하고 `True`. 전이 실패는 `LinearError`."""
        node = self._resolve(identifier)
        if node["state"]["name"] != "Todo":
            return False
        states = {s["name"]: s["id"] for s in node["team"]["states"]["nodes"]}
        if "In Progress" not in states:
            raise LinearError(f"상태 'In Progress'가 없습니다. 가능: {sorted(states)}")
        result = self._gql(_UPDATE_MUTATION, {"id": node["id"], "stateId": states["In Progress"]})
        if not result.get("issueUpdate", {}).get("success"):
            raise LinearError(f"{identifier} 선점(In Progress 전이)에 실패했습니다: {result}")
        return True

    def comment(self, identifier: str, body: str) -> None:
        node = self._resolve(identifier)
        result = self._gql(_COMMENT_MUTATION, {"id": node["id"], "body": body})
        if not result.get("commentCreate", {}).get("success"):
            raise LinearError(f"{identifier} 댓글 작성에 실패했습니다: {result}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.linear", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("todo-list")
    p = sub.add_parser("show")
    p.add_argument("identifier")
    p = sub.add_parser("comment")
    p.add_argument("identifier")
    p.add_argument("body")
    p = sub.add_parser("set-state")
    p.add_argument("identifier")
    p.add_argument("state")
    args = parser.parse_args(argv)

    client = LinearClient()
    if args.cmd == "todo-list":
        for issue in client.todo_issues():
            priority = "P-" if issue.priority == 0 else f"P{issue.priority}"
            print(f"{issue.identifier}\t{priority}\t{issue.title}")
    elif args.cmd == "show":
        issue = client.show(args.identifier)
        print(f"{issue.identifier} [{issue.state}] {issue.title}\n\n{issue.description}")
    elif args.cmd == "comment":
        client.comment(args.identifier, args.body)
        print("댓글을 남겼습니다.")
    elif args.cmd == "set-state":
        client.set_state(args.identifier, args.state)
        print(f"{args.identifier} → {args.state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
