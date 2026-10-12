"""이슈 검색·생성·수정의 GraphQL 문서와 호출.

어떤 필드를 건드리나는 `ISSUE_FIELDS`와 아래 두 변수 함수가 유일한 출처입니다.
승인 카드도 같은 함수를 봅니다. 카드가 판정을 따로 구현하면 카드에 안 뜬 필드가
실제로 나갑니다.
"""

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
"""승인 카드가 「지금 값 → 새 값」을 이름으로 적으려고 고치기 전에 읽는 값입니다."""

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
"""`APP-249` 같은 팀 키-숫자 모양입니다. 이 모양이면 제목 검색 대신 그 이슈 하나를 찾습니다."""

UNCHANGED = -1
"""수정에서 "그대로 둠", 생성에서 "지정하지 않음"입니다. `0`은 우선순위를 지우라는
값이라 이 자리를 못 씁니다."""

NO_PRIORITY: tuple[object, ...] = (None, 0, UNCHANGED)
"""생성에서 "지정하지 않음"인 값들입니다. Linear에서 `0`도 "없음"입니다."""

ISSUE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("assignee_id", "assigneeId", "담당자"),
    ("priority", "priority", "우선순위"),
    ("label_ids", "labelIds", "라벨"),
    ("state_id", "stateId", "상태"),
    ("due_date", "dueDate", "마감일"),
    ("project_id", "projectId", "프로젝트"),
)
"""생성·수정이 함께 받는 여섯 필드입니다: 인자 이름, GraphQL 변수 이름, 카드의 한글 이름.

한글 이름은 승인 카드가 씁니다. 이름만 `tools/`로 떼면 필드 목록이 두 벌이 되고,
한쪽에 필드를 더한 사람이 카드를 안 고쳐서 카드에 안 뜬 필드가 나갑니다.
"""

NOT_FOUND_MARKERS = ("entity not found", "could not find referenced")
"""식별자 조회에서 "없는 이슈"로 볼 오류 문구입니다. 여기 안 걸리는 오류는 원문
그대로 올립니다. 우리 쿼리가 깨진 것까지 "없다"로 바꾸면 진짜 원인을 잃습니다."""


def create_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """생성이 보낼 여섯 필드입니다. 지정 안 한 것은 키를 빼지 않고 `null`로 둡니다.

    안 준 값을 빈 문자열로 보내면 Linear가 없는 대상으로 읽고 거절합니다. 수정과
    반대인 이유는 새 이슈에는 `null`이 지울 기존 값이 없어서입니다.

    `label_ids`만 예외입니다. Linear가 `labelIds`에는 `null`을 안 받아서, 안 줄
    때는 키째로 뺍니다. 라벨을 안 붙이는 평범한 생성이 전부 여기서 막혔습니다.

    승인 카드가 Pydantic 변환 전에 이 함수를 부르므로 검증 전 값에도 안전해야
    합니다. 타입 검사나 크기 비교를 쓰지 마세요.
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
    """수정이 보낼 변수입니다 (`id` 제외). 그대로 두는 필드는 키째로 뺍니다.

    GraphQL은 변수가 없으면 그 필드를 건드리지 않지만 `null`은 "지워라"입니다.
    담당자만 붙이려는 요청에 `projectId: null`이 실리면 이슈가 프로젝트에서 떨어집니다.

    진위 판정을 쓰면 안 됩니다. `priority=0`은 "지워라", `label_ids=[]`는 "전부
    지워라"인데 둘 다 조용히 빠집니다. `assignee_id`·`due_date`·`project_id`는
    `None`이 "그대로"라 `is not None`으로 보고, `""`("지워라")은 `null`로 바꿔
    보냅니다. `state_id`만 지울 수 없어서 빈 값이 "그대로"입니다.

    `create_variables`와 같은 이유로 검증 전 값에도 안전해야 합니다.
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
    """`APP-249` 같은 식별자로 이슈 하나를 찾습니다. 없으면 `None`입니다.

    없는 이슈는 값이 아니라 GraphQL `errors`로 옵니다. `NOT_FOUND_MARKERS`에 걸리는
    것만 `None`으로 바꾸고 나머지는 원문 그대로 올립니다. HTTP 실패도 여기서 안
    삼킵니다. 401이 "없다"로 바뀌면 만료된 연동을 영영 못 찾습니다.
    """
    try:
        data = await execute(transport, token, ISSUE_BY_IDENTIFIER_QUERY, {"id": term.upper()})
    except LinearError as exc:
        if any(marker in exc.detail.lower() for marker in NOT_FOUND_MARKERS):
            return None
        raise
    return child(data, "issue")


async def issue_state(transport: Transport, token: str, issue_id: str) -> dict[str, Any] | None:
    """고치기 전 이슈의 지금 값(팀·담당·상태·프로젝트·라벨 이름 포함)입니다."""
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
    """이슈를 만듭니다. `replay_key`가 같으면 두 번째 요청이 실패합니다.

    Linear가 클라이언트가 정한 `id`를 받아서, 그것을 멱등 키로 씁니다. 승인 뒤
    쓰기가 반영됐는데 checkpoint 전에 죽으면 재개가 이 호출을 한 번 더 하는데,
    같은 `id`면 Linear가 거절해서 이슈가 둘 되지 않습니다. 거절은 실패로 올라가고
    모델이 사용자에게 알립니다 — 조용한 중복보다 낫습니다.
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
    """이슈를 고칩니다. 같은 값을 두 번 써도 결과가 같아서 멱등 키가 없습니다."""
    data = await execute(transport, token, UPDATE_MUTATION, {"id": issue_id, **changes})
    return child(child(data, "issueUpdate"), "issue")


def _replay_id(replay_key: str) -> str:
    """같은 키에서 항상 같은 UUID가 나옵니다. Linear의 `id`는 버전 4여야 합니다.

    해시로 만들어야 재개가 같은 값을 다시 내는데, 해시가 만드는 것은 버전 5입니다.
    그래서 해시 그대로 두고 버전 자리만 4로 바꿉니다.
    """
    key = uuid5(NAMESPACE_URL, f"heymoa:linear:issue:{replay_key}")
    return str(UUID(int=key.int, version=4))
