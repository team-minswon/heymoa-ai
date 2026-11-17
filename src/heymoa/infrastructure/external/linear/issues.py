"""Linear 이슈 검색·생성·수정의 GraphQL 문서와 호출을 담습니다."""

import re
from collections.abc import Mapping
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.external.linear.client import LinearError, child, execute, nodes

__all__ = [
    "ISSUE_FIELDS",
    "ISSUE_IDENTIFIER",
    "NO_PRIORITY",
    "UNCHANGED",
    "create_issue",
    "create_variables",
    "issue_by_identifier",
    "issue_state",
    "search_by_title",
    "update_issue",
    "update_variables",
]

SEARCH_QUERY = """
query Search($term: String!) {
  issueSearch(filter: {title: {containsIgnoreCase: $term}}, first: 10) {
    nodes {
      id
      identifier
      title
      state { name }
      url
      labels(first: 20) { nodes { id name } pageInfo { hasNextPage } }
    }
  }
}
"""

ISSUE_BY_IDENTIFIER_QUERY = """
query IssueByIdentifier($id: String!) {
  issue(id: $id) {
    id
    identifier
    title
    state { name }
    url
    labels(first: 20) { nodes { id name } pageInfo { hasNextPage } }
  }
}
"""

ISSUE_STATE_QUERY = """
query IssueState($id: String!) {
  issue(id: $id) {
    identifier
    title
    priority
    dueDate
    team { id name }
    assignee { id name }
    state { id name }
    project { id name }
    labels(first: 50) { nodes { id name } }
  }
}
"""
"""고치기 전에 이슈의 지금 값을 이름과 함께 읽는 질의입니다."""

CREATE_MUTATION = """
mutation Create(
  $id: String, $teamId: String!, $projectId: String, $title: String!, $description: String,
  $assigneeId: String, $priority: Int, $labelIds: [String!], $stateId: String,
  $dueDate: TimelessDate
) {
  issueCreate(input: {
    id: $id, teamId: $teamId, projectId: $projectId, title: $title, description: $description,
    assigneeId: $assigneeId, priority: $priority, labelIds: $labelIds, stateId: $stateId,
    dueDate: $dueDate
  }) {
    issue { identifier url }
  }
}
"""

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

ISSUE_IDENTIFIER = re.compile(r"^[a-z]+-\d+$", re.IGNORECASE)
"""`APP-249` 같은 팀 키-숫자 식별자 모양입니다."""

UNCHANGED = -1
"""수정에서는 "그대로 둠", 생성에서는 "지정하지 않음"을 뜻하는 우선순위 값입니다."""

NO_PRIORITY: tuple[object, ...] = (None, 0, UNCHANGED)
"""생성에서 "지정하지 않음"으로 보는 우선순위 값들입니다."""

ISSUE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("assignee_id", "assigneeId", "담당자"),
    ("priority", "priority", "우선순위"),
    ("label_ids", "labelIds", "라벨"),
    ("state_id", "stateId", "상태"),
    ("due_date", "dueDate", "마감일"),
    ("project_id", "projectId", "프로젝트"),
)
"""생성·수정이 함께 받는 필드입니다. (인자 이름, GraphQL 변수 이름, 승인 카드의 한글 이름) 순서입니다."""

NOT_FOUND_MARKERS = ("entity not found", "could not find referenced")
"""식별자 조회에서 "없는 이슈"로 볼 오류 문구입니다."""


def create_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """생성이 보낼 변수를 만듭니다.

    지정하지 않은 필드는 `null` 로 두고, `label_ids` 만 키째로 뺍니다. 검증 전 값을 받아도 안전합니다.
    """
    variables: dict[str, Any] = {}
    for arg, variable, _ in ISSUE_FIELDS:
        value = args.get(arg)
        if arg == "priority" and value in NO_PRIORITY:
            value = None
        if arg == "label_ids" and not value:
            continue
        variables[variable] = value or None
    return variables


def update_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """수정이 보낼 변수를 만듭니다(`id` 제외).

    그대로 두는 필드는 키째로 빼고, 빈 문자열(지우기)은 `null` 로 바꿉니다. `state_id` 는 빈 값이면
    그대로 둡니다. 검증 전 값을 받아도 안전합니다.
    """
    variables: dict[str, Any] = {}
    for arg, variable, _ in ISSUE_FIELDS:
        value = args.get(arg)
        if arg == "priority":
            if value is not None and value != UNCHANGED:
                variables[variable] = value
        elif arg == "state_id":
            if value:
                variables[variable] = value
        elif value is not None:
            variables[variable] = value if arg == "label_ids" else value or None
    return variables


async def search_by_title(transport: Transport, token: str, term: str) -> list[dict[str, Any]]:
    data = await execute(transport, token, SEARCH_QUERY, {"term": term})
    return nodes(data, "issueSearch")


async def issue_by_identifier(transport: Transport, token: str, term: str) -> dict[str, Any] | None:
    """`APP-249` 같은 식별자로 이슈 하나를 찾습니다.

    Returns:
        없는 이슈면 None 입니다.

    Raises:
        LinearError: `NOT_FOUND_MARKERS` 에 걸리지 않는 GraphQL 오류일 때입니다.
    """
    try:
        data = await execute(transport, token, ISSUE_BY_IDENTIFIER_QUERY, {"id": term.upper()})
    except LinearError as exc:
        if any(marker in exc.detail.lower() for marker in NOT_FOUND_MARKERS):
            return None
        raise
    return child(data, "issue")


async def issue_state(transport: Transport, token: str, issue_id: str) -> dict[str, Any] | None:
    """고치기 전 이슈의 지금 값을 팀·담당·상태·프로젝트·라벨 이름과 함께 읽습니다."""
    return child(await execute(transport, token, ISSUE_STATE_QUERY, {"id": issue_id}), "issue")


async def create_issue(
    transport: Transport,
    token: str,
    *,
    replay_key: str,
    team_id: str,
    title: str,
    description: str,
    fields: Mapping[str, Any],
) -> dict[str, Any] | None:
    """이슈를 만듭니다.

    Args:
        replay_key: 멱등 키입니다. 같은 키로 다시 만들면 Linear 가 거절합니다.
    """
    variables: dict[str, Any] = {
        "id": _replay_id(replay_key),
        "teamId": team_id,
        "title": title,
        "description": description,
        **create_variables(fields),
    }
    data = await execute(transport, token, CREATE_MUTATION, variables)
    return child(child(data, "issueCreate"), "issue")


async def update_issue(
    transport: Transport, token: str, issue_id: str, changes: Mapping[str, Any]
) -> dict[str, Any] | None:
    """이슈를 고칩니다."""
    data = await execute(transport, token, UPDATE_MUTATION, {"id": issue_id, **changes})
    return child(child(data, "issueUpdate"), "issue")


def _replay_id(replay_key: str) -> str:
    """키에서 항상 같은 버전 4 UUID 를 만듭니다."""
    key = uuid5(NAMESPACE_URL, f"heymoa:linear:issue:{replay_key}")
    return str(UUID(int=key.int, version=4))
