"""이슈 검색·생성·수정. 고치기 사슬은 `search_issues` → `update_issue`입니다.

쿼리와 렌더는 항상 같이 바뀌어서 한 파일입니다. 250줄을 넘지만 그중 70줄이
GraphQL 문서입니다.
"""

import re
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.infrastructure.agent.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.linear.client import (
    LinearError,
    ToolReturn,
    child,
    execute,
    has_more,
    linear_tool,
    nodes,
)
from heymoa.infrastructure.tools.result import failure, success

__all__ = [
    "ISSUE_FIELDS",
    "build_create_issue",
    "build_search_issues",
    "build_update_issue",
    "create_variables",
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

CREATE_MUTATION = """
mutation Create(
  $teamId: String!, $projectId: String, $title: String!, $description: String,
  $assigneeId: String, $priority: Int, $labelIds: [String!], $stateId: String,
  $dueDate: TimelessDate
) {
  issueCreate(input: {
    teamId: $teamId, projectId: $projectId, title: $title, description: $description,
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

PRIORITIES = "0 없음, 1 긴급, 2 높음, 3 보통, 4 낮음"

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

이 표와 아래 두 함수가 "어떤 필드를 건드리나"의 유일한 출처입니다. 승인 카드가
같은 판정을 따로 구현하면 카드에 안 뜬 필드가 실제로 나갑니다.
"""

LABELS_TRUNCATED = (
    " · [경고] 라벨이 더 있는데 목록이 여기서 잘렸습니다."
    " 안 보이는 라벨이 있으므로 **이 이슈에는 label_ids를 절대 보내지 마세요** —"
    " 보내면 여기 안 적힌 라벨이 지워집니다."
    " 라벨을 바꿔야 하면 사용자에게 Linear에서 직접 바꿔 달라고 안내해 주세요."
)
"""상한을 올리는 것으로는 못 막습니다. `labelIds`가 교체 시맨틱이라 못 본 라벨이
하나라도 있으면 "전체 목록"이 전체가 아닙니다. 그래서 경고가 아니라 금지로 씁니다."""

NOT_FOUND_MARKERS = ("entity not found", "could not find referenced")
"""식별자 조회에서 "없는 이슈"로 볼 오류 문구입니다. 여기 안 걸리는 오류는 원문
그대로 내보냅니다. 우리 쿼리가 깨진 것까지 "없다"로 바꾸면 진짜 원인을 잃습니다."""


def _priority_error(priority: int) -> str | None:
    """범위 밖 값을 조용히 버리면 부분 실패가 성공으로 보입니다. HTTP 호출 전에 봅니다."""
    if priority == UNCHANGED or 0 <= priority <= 4:
        return None
    return (
        f"priority 값이 올바르지 않습니다: {priority}. {PRIORITIES} 중 하나로 다시 시도해 주세요."
    )


def create_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """생성이 보낼 여섯 필드입니다. 지정 안 한 것은 키를 빼지 않고 `null`로 둡니다.

    안 준 값을 빈 문자열로 보내면 Linear가 없는 대상으로 읽고 거절합니다. 수정과
    반대인 이유는 새 이슈에는 `null`이 지울 기존 값이 없어서입니다.

    승인 카드가 Pydantic 변환 전에 이 함수를 부르므로 검증 전 값에도 안전해야
    합니다. 타입 검사나 크기 비교를 쓰지 마세요.
    """
    variables: dict[str, Any] = {}
    for arg, variable, _ in ISSUE_FIELDS:
        value = args.get(arg)
        if arg == "priority" and value in NO_PRIORITY:
            value = None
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


def _label_text(node: dict[str, Any]) -> str:
    """라벨을 `이름 · id: <id>` 모양으로 씁니다.

    `labelIds`가 교체 시맨틱이라 모델이 전체 목록을 다시 보내야 하고, id가 없으면
    이름을 보내서 거절당합니다. 뒤가 남았으면 그 사실까지 반드시 씁니다.
    """
    found = nodes(node, "labels")
    listed = ", ".join(f"{n['name']} · id: {n['id']}" for n in found) if found else "없음"
    return listed + LABELS_TRUNCATED if has_more(node, "labels") else listed


def _write_success(issue: dict[str, Any], verb: str) -> ToolReturn:
    """생성·수정 성공을 만듭니다.

    `url`·`identifier`가 없거나 문자열이 아니어도 성공은 성공입니다. 이 시점엔
    쓰기가 이미 반영된 뒤라, 응답 모양 하나로 실패로 뒤집으면 모델이 같은 쓰기를
    다시 보내 이슈가 둘이 됩니다. 빠진 것만 빼고 알립니다.
    """
    identifier = issue.get("identifier")
    url = issue.get("url")
    link = url if isinstance(url, str) else None
    named = f"{identifier} 이슈를" if isinstance(identifier, str) and identifier else "이슈를"
    text = f"{named} {verb}"
    return success(text + f": {link}" if link else text, url=link)


def _issue_line(node: dict[str, Any]) -> str:
    return (
        f"- {node['identifier']} {node['title']} ({node['state']['name']}) {node['url']}"
        f" · id: {node['id']} · 라벨: {_label_text(node)}"
    )


async def _issue_by_identifier(
    deps: ToolDeps, runtime: ToolRuntime[AgentContext], term: str
) -> ToolReturn:
    """`APP-249` 같은 식별자로 이슈 하나를 찾습니다.

    없는 이슈는 값이 아니라 GraphQL `errors`로 옵니다. `NOT_FOUND_MARKERS`에 걸리는
    것만 "못 찾았다"로 바꾸고, 나머지는 원문 그대로 올립니다. HTTP 실패도 여기서
    안 삼킵니다. 401이 "없다"로 바뀌면 만료된 연동을 영영 못 찾습니다.
    """
    try:
        data = await execute(deps, runtime, ISSUE_BY_IDENTIFIER_QUERY, {"id": term.upper()})
    except LinearError as exc:
        if any(marker in str(exc).lower() for marker in NOT_FOUND_MARKERS):
            return failure("그 이슈를 찾지 못했습니다.")
        raise
    issue = child(data, "issue")
    if not issue:
        return failure("그 이슈를 찾지 못했습니다.")
    return success(_issue_line(issue))


def build_search_issues(deps: ToolDeps) -> BaseTool:
    @linear_tool("linear_search_issues")
    async def linear_search_issues(term: str, runtime: ToolRuntime[AgentContext]) -> ToolReturn:
        """Linear 이슈를 찾습니다.

        `term`이 `APP-249`처럼 팀 키-숫자 식별자 모양이면 그 이슈 하나를 정확히
        찾습니다. 그 모양이 아니면 제목에 `term`이 들어간 이슈를 찾습니다
        (대소문자 구분 없음).

        이슈를 고치기 전에 이 도구로 `issue_id`(UUID)와 현재 라벨을 확인합니다.
        라벨을 바꿀 때 현재 라벨을 빠뜨리면 지워집니다.

        라벨 줄에 `[경고]`가 붙어 있으면 라벨 목록이 잘린 것입니다. 그때는
        `linear_update_issue`에 `label_ids`를 넣지 마세요. 안 보이는 라벨이
        지워집니다. 라벨을 바꿔야 하는 요청이면 사용자에게 Linear에서 직접 바꿔
        달라고 안내하고 나머지 필드만 고칩니다.
        """
        if ISSUE_IDENTIFIER.match(term):
            return await _issue_by_identifier(deps, runtime, term)
        data = await execute(deps, runtime, SEARCH_QUERY, {"term": term})
        found = nodes(data, "issueSearch")
        if not found:
            return success("그 제목으로 찾은 이슈가 없습니다.")
        return success("\n".join(_issue_line(n) for n in found))

    return linear_search_issues


def build_create_issue(deps: ToolDeps) -> BaseTool:
    @linear_tool("linear_create_issue")
    async def linear_create_issue(
        team_id: str,
        title: str,
        runtime: ToolRuntime[AgentContext],
        description: str = "",
        project_id: str = "",
        assignee_id: str = "",
        priority: int = 0,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str = "",
    ) -> ToolReturn:
        """Linear 이슈를 만듭니다. 실행 전에 사용자 승인을 받습니다.

        `team_id`는 `linear_list_teams`에서, 나머지 id는 전부
        `linear_list_team_options` 결과에서 고릅니다. 프로젝트가 하나면 그것을 붙이고,
        여럿이면 사용자에게 이름으로 물어봅니다. 프로젝트 없이 만들어도 됩니다.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        `-1`(또는 안 넘김)은 `0`과 똑같이 "지정하지 않음"입니다. 그 밖의 값은 거부됩니다.
        `due_date`는 `2026-08-03` 형식입니다.
        """
        error = _priority_error(priority)
        if error:
            return failure(error)
        data = await execute(
            deps,
            runtime,
            CREATE_MUTATION,
            {
                "teamId": team_id,
                "title": title,
                "description": description,
                # 여섯 필드의 판정은 create_variables가 갖습니다. 승인 카드도 같은
                # 함수를 봐야 카드와 실제 요청이 안 어긋납니다.
                **create_variables(
                    {
                        "assignee_id": assignee_id,
                        "priority": priority,
                        "label_ids": label_ids,
                        "state_id": state_id,
                        "due_date": due_date,
                        "project_id": project_id,
                    }
                ),
            },
        )
        issue = child(child(data, "issueCreate"), "issue")
        if not issue:
            return failure("이슈를 만들지 못했습니다.")
        return _write_success(issue, "만들었습니다")

    return linear_create_issue


def build_update_issue(deps: ToolDeps) -> BaseTool:
    @linear_tool("linear_update_issue")
    async def linear_update_issue(
        issue_id: str,
        runtime: ToolRuntime[AgentContext],
        assignee_id: str | None = None,
        priority: int = UNCHANGED,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str | None = None,
        project_id: str | None = None,
    ) -> ToolReturn:
        """Linear 이슈를 고칩니다. 실행 전에 사용자 승인을 받습니다.

        `issue_id`는 `linear_search_issues` 결과의 `id`(UUID)입니다. 나머지 id는
        `linear_list_team_options` 결과에서 고릅니다.

        안 넘긴 값은 그대로 둡니다. `assignee_id`·`due_date`·`project_id`는 안
        넘기면 그대로 두고, 빈 문자열 `""`을 보내면 그 필드를 지웁니다. 담당자를
        빼거나 마감일·프로젝트를 없애는 요청이 이 모양입니다. `due_date`는
        `2026-08-03` 형식입니다. `state_id`는 지울 수 없습니다. 안 넘기면 그대로
        두고 값을 보내면 그 상태로 바꿉니다.

        `label_ids`는 전체 목록입니다. 라벨 하나를 더하려면 현재 라벨 id를 전부
        담고 새 id를 더해 보냅니다. 새 id만 보내면 기존 라벨이 지워집니다. 빈
        리스트 `[]`는 라벨을 전부 지웁니다.

        `linear_search_issues`의 라벨 줄에 `[경고]`가 있었으면 `label_ids`를 아예
        빼고 부릅니다. 목록이 잘려 있어 전체 목록을 만들 수 없습니다. 사용자에게
        Linear에서 직접 바꿔 달라고 안내해 주세요.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        기본값 `-1`(또는 안 넘김)은 그대로 두고, `0`을 보내면 우선순위를 지웁니다.
        """
        error = _priority_error(priority)
        if error:
            return failure(error)
        changes = update_variables(
            {
                "assignee_id": assignee_id,
                "priority": priority,
                "label_ids": label_ids,
                "state_id": state_id,
                "due_date": due_date,
                "project_id": project_id,
            }
        )
        if not changes:
            return failure("바꿀 내용이 없습니다. 무엇을 바꿀지 알려 주세요.")
        data = await execute(deps, runtime, UPDATE_MUTATION, {"id": issue_id, **changes})
        issue = child(child(data, "issueUpdate"), "issue")
        if not issue:
            return failure("이슈를 수정하지 못했습니다.")
        return _write_success(issue, "수정했습니다")

    return linear_update_issue
