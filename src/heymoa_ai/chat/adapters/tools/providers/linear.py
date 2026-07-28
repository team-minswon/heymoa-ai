"""Linear 도구 묶음.

**SDK를 안 씁니다.** 엔드포인트 하나에 GraphQL 한 번이면 끝이고, SDK를 붙이면
의존성이 늘고 인증 방식이 갈립니다.

두 사슬입니다. 만들 때는 `list_teams` → `list_team_options` → `create_issue`,
고칠 때는 `search_issues` → `update_issue`입니다. 모델이 id를 지어내지 않게
각 단계가 다음 단계의 인자를 줍니다.

**코드 355줄로 250줄 선을 넘었지만 아직 안 쪼갭니다.** 그중 70줄이 GraphQL 문서라
로직은 285줄이고, 쿼리와 렌더 함수는 항상 같이 바뀝니다 (라벨 잘림을 알리려고
`pageInfo`를 쿼리에 더하니 `_label_text`도 같이 바뀌었습니다).
`_linear_tool`과 `_child`·`_nodes`·`_has_more`도 seam이 아닙니다 — GraphQL relay 모양
(`nodes`·`pageInfo`)에 붙어 있어서 provider 공용으로 올릴 것이 아니고, 도구 선언과
같은 파일에 있어야 "`@tool`을 직접 쓰지 말라"가 읽힙니다.

**`ISSUE_FIELDS`와 `create_variables`·`update_variables`는 밖에서도 읽습니다**
(승인 카드). 그래도 여기 둡니다 — 무엇을 보낼지 정하는 판정이라 mutation 바로 옆에
있어야 하고, `providers/`는 "연동 하나가 파일 하나"라서 Linear만 두 파일이 되면
그 규약이 깨집니다. 도구가 하나 더 늘면 그때 `providers/linear/` 폴더로 쪼갭니다.
"""

import functools
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.chat.adapters.runtime import ChatContext
from heymoa_ai.chat.adapters.tools.http import (
    MALFORMED,
    FailureError,
    as_dict,
    bearer,
    request,
    rows,
)
from heymoa_ai.chat.adapters.tools.result import failure, success
from heymoa_ai.chat.adapters.tools.spec import ToolReturn, ToolSpec
from heymoa_ai.chat.adapters.tools.types import ChatDeps

__all__ = ["ISSUE_FIELDS", "SPECS", "create_variables", "update_variables"]

logger = logging.getLogger(__name__)

API = "https://api.linear.app/graphql"
CREDENTIAL = "linear"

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
"""라벨만 루트 `issueLabels`에서 가져옵니다. **`team { labels }`는 전역 라벨을 못 봅니다** —
이 워크스페이스의 `Improvement`·`Bug`·`Feature`가 팀에 안 걸린 전역 라벨입니다.
"""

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

_ISSUE_IDENTIFIER = re.compile(r"^[a-z]+-\d+$", re.IGNORECASE)
"""`APP-249` 같은 팀 키-숫자 식별자 모양입니다. 이 모양이면 제목 검색이 아니라
`issue(id:)`로 그 이슈 하나를 정확히 찾습니다.
"""

PRIORITIES = "0 없음, 1 긴급, 2 높음, 3 보통, 4 낮음"

UNCHANGED = -1
"""수정에서 "그대로 둠", 생성에서 "지정하지 않음"입니다. `0`은 **우선순위 없음으로
지우라는 값**이라 이 자리를 못 씁니다."""

NO_PRIORITY: tuple[object, ...] = (None, 0, UNCHANGED)
"""생성에서 "우선순위를 지정하지 않음"인 값들입니다. Linear에서 `0`도 "없음"이라
`UNCHANGED`와 같이 안 보내는 것과 같습니다."""

ISSUE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("assignee_id", "assigneeId", "담당자"),
    ("priority", "priority", "우선순위"),
    ("label_ids", "labelIds", "라벨"),
    ("state_id", "stateId", "상태"),
    ("due_date", "dueDate", "마감일"),
    ("project_id", "projectId", "프로젝트"),
)
"""생성·수정이 함께 받는 여섯 필드입니다: 인자 이름, GraphQL 변수 이름, 승인 카드에 쓸 한글 이름.

**이 표와 아래 두 함수가 "어떤 필드를 건드리는가"의 유일한 출처입니다.** 승인 카드
(`approval_gate.summarize`)가 같은 판정을 따로 구현했다가, 카드에 안 뜬 우선순위가
실제로는 나가는 결함이 리뷰에서 나왔습니다. 카드도 이 함수들에게 물어봅니다.
"""

LABELS_TRUNCATED = (
    " · [경고] 라벨이 더 있는데 목록이 여기서 잘렸습니다."
    " 안 보이는 라벨이 있으므로 **이 이슈에는 label_ids를 절대 보내지 마세요** —"
    " 보내면 여기 안 적힌 라벨이 지워집니다."
    " 라벨을 바꿔야 하면 사용자에게 Linear에서 직접 바꿔 달라고 안내해 주세요."
)
"""`labels(first: 20)` 뒤가 남았을 때 붙습니다.

**상한을 올리는 것으로는 안 됩니다.** `labelIds`가 교체 시맨틱이라, 못 본 라벨이
하나라도 있으면 모델이 보내는 "전체 목록"이 전체가 아니고 나머지는 지워집니다.
그래서 잘렸다는 사실을 모델이 읽는 본문에 싣고, 경고가 아니라 금지로 씁니다.
"""

NOT_FOUND_MARKERS = ("entity not found", "could not find referenced")
"""식별자 조회에서 "없는 이슈"로 볼 GraphQL 오류 문구입니다.

**여기 안 걸리는 오류는 원문 그대로 내보냅니다.** `Argument Validation Error`처럼
우리 쿼리가 깨진 경우까지 "그 이슈가 없습니다"로 바꾸면 사용자는 멀쩡한 이슈를
없다고 듣고, 우리는 진짜 원인을 잃습니다.
"""

SECTION_CHARS = 900
"""`list_team_options`의 섹션 하나가 쓸 수 있는 글자 수입니다.

**섹션마다 따로 묶습니다.** 통짜로 `ToolSpec.max_chars`(4000)를 쓰면 프로젝트·담당자가
예산을 다 먹고, 끝에서부터 자르는 `clamp`가 뒤의 `[상태]`·`[라벨]`을 통째로 지웁니다.
모델은 상태 id도 라벨 id도 못 보고, 빠졌다는 것조차 모릅니다. 넷을 합쳐도 4000 안이라
`clamp`와 싸우지 않습니다.
"""

SECTION_CUT = "- (뒤는 생략했습니다. 여기 없는 것을 찾는다면 사용자에게 이름을 물어봐 주세요)"


class LinearError(FailureError):
    """Linear가 GraphQL `errors`로 돌려준 실패입니다.

    **HTTP 실패와 구분해야 합니다.** 식별자 조회는 "없는 이슈"를 `errors`로 받아서
    "못 찾았습니다"로 바꿔야 하는데, 같은 자리에서 401까지 삼키면 만료된 연동이
    "그 이슈가 없다"로 보입니다.
    """


type _Body = Callable[..., Awaitable[ToolReturn]]
"""도구 본문입니다. 서명은 `@tool`이 원본에서 다시 읽으므로 여기서는 안 좁힙니다."""


def _linear_tool(name: str) -> Callable[[_Body], BaseTool]:
    """도구 하나를 선언합니다. **이 파일에서 `@tool`을 직접 쓰지 마세요.**

    요청부터 렌더링까지 본문 전체가 이 경계 안에서 돕니다. 예전에는 도구마다 손으로
    `try/except FailureError`를 쳤고 그 폭이 제각각이라 렌더링이 자꾸 경계 밖에
    남았습니다. 그 결함(모양이 틀린 200이 렌더 자리에서 `TypeError`를 내고, 도구 밖으로
    나간 예외를 `ToolNode`가 다시 던져 턴이 통째로 죽음)이 리뷰 **세 회차 연속** 이
    파일에서 나왔습니다. 자리를 하나씩 막으면 다음 회차에 네 번째 자리가 나옵니다.
    그래서 도구를 만드는 길 자체를 경계로 바꿨습니다 — 도구가 하나 늘어도, 렌더 줄이
    하나 늘어도 이 안입니다. **도구별 `try`로 되돌리지 마세요.**

    **잡는 범위는 좁혀 뒀습니다.** `FailureError`는 사용자에게 보일 문구를 이미 갖고
    있으니 그대로 싣고, `TypeError`·`AttributeError`·`LookupError`는 응답을 인덱싱하거나
    속성 접근할 때 모양이 틀리면 나오는 것들이라 여기서 받습니다. 그 밖의 예외는 안
    잡습니다 — 우리 로직의 버그까지 실패한 `ToolResult`로 덮으면 영영 안 보입니다.
    받은 것도 **traceback을 통째로 로그에 남깁니다.** 사용자에게는 문구 하나만
    가지만, 진짜 원인이 우리 코드였는지는 로그로 가려낼 수 있어야 합니다.
    """

    def bind(body: _Body) -> BaseTool:
        @functools.wraps(body)
        async def guarded(*args: Any, **kwargs: Any) -> ToolReturn:
            try:
                return await body(*args, **kwargs)
            except FailureError as exc:
                return failure(str(exc))
            except (TypeError, AttributeError, LookupError):
                logger.exception("Linear 응답을 읽지 못했습니다: tool=%s", name)
                return failure(MALFORMED)

        return tool(name, response_format="content_and_artifact")(guarded)

    return bind


async def _query(
    deps: ChatDeps,
    runtime: ToolRuntime[ChatContext],
    query: str,
    variables: dict[str, object] | None = None,
) -> dict[str, Any]:
    """GraphQL 한 번. `errors`가 있으면 `LinearError`로 올립니다.

    Linear는 request-level 실패를 **200과 함께** `{"errors": [...], "data": null}`로
    돌려줍니다. `data`를 빈 딕셔너리로 치환하면 "팀이 없습니다" 같은 거짓 빈 결과가 나가서,
    `list_teams`는 이슈 생성 흐름을 막고 `list_team_options`는 모델이 프로젝트를 생략하게
    만듭니다.

    **조회 도구 셋과 쓰기 도구 둘이 함께 씁니다.** 그래서 문구를 "조회"로 고정하면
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
        raise LinearError(f"Linear 요청에 실패했습니다: {detail or '알 수 없는 오류'}"[:200])
    data = body.get("data")
    return {} if data is None else as_dict(data)


def _child(container: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    """`{key: {...}}`의 안쪽 객체를 꺼냅니다. `null`이면 `None`, 객체가 아니면 실패입니다.

    **`or {}`로 넘기지 않습니다.** 그러면 `{"labels": "upstream error"}`가 "라벨이
    없는 이슈"와 똑같이 보입니다. 없는 것과 틀린 것은 다른 결과여야 합니다.
    """
    inner = as_dict(container).get(key) if container is not None else None
    return None if inner is None else as_dict(inner)


def _nodes(container: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    """`{key: {nodes: [...]}}`를 꺼냅니다. 중간이 `null`이어도 빈 목록입니다.

    **모양 검증은 `as_dict()`·`rows()`에 맡깁니다.** `nodes`가 리스트가 아니거나 항목에
    딕셔너리가 아닌 게 섞여 있으면(프록시가 200과 함께 `["upstream error"]`를 주는
    경우) `FailureError`로 올립니다 — GitHub provider가 APP-268에서 같은 결함을
    `rows()`로 막은 것과 같은 경계입니다.
    """
    nodes = (_child(container, key) or {}).get("nodes")
    return [] if nodes is None else rows(nodes)


def _has_more(container: dict[str, Any] | None, key: str) -> bool:
    """`{key: {pageInfo: {hasNextPage}}}`를 읽습니다. 중간이 `null`이어도 `False`입니다."""
    return bool((_child(_child(container, key), "pageInfo") or {}).get("hasNextPage"))


def _section(title: str, lines: list[str]) -> str:
    """`[제목]` 아래에 `SECTION_CHARS`까지만 싣고, 잘랐으면 그 사실을 섹션 안에 적습니다."""
    kept: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > SECTION_CHARS:
            kept.append(SECTION_CUT)
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join([f"[{title}]", *kept])


def _priority_error(priority: int) -> str | None:
    """유효하면 `None`을, 아니면 사용자에게 보일 오류 문구를 돌려줍니다.

    **범위 밖 값을 조용히 버리면 안 됩니다.** 다른 필드와 같이 온 잘못된 priority가
    무시된 채 나머지만 반영되고 성공 메시지가 나가면, 사용자는 실제로는 부분 실패한
    요청을 성공으로 압니다. 생성·수정 둘 다 HTTP 호출 **전에** 이걸 봅니다.
    """
    if priority == UNCHANGED or 0 <= priority <= 4:
        return None
    return (
        f"priority 값이 올바르지 않습니다: {priority}. {PRIORITIES} 중 하나로 다시 시도해 주세요."
    )


def create_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """생성이 보낼 여섯 필드입니다. 지정 안 한 것은 키를 빼지 않고 `null`로 둡니다.

    **안 준 값을 빈 문자열로 보내면 안 됩니다.** Linear가 없는 대상으로 읽고 거절합니다.
    수정과 정반대인 이유는 새 이슈에는 `null`이 지울 기존 값이 없기 때문입니다.

    **모델이 보낸 검증 전 값에도 안전해야 합니다** — 승인 카드가 Pydantic 변환 **전에**
    이 함수를 부릅니다. 타입 검사(`isinstance`)나 크기 비교(`> 0`)를 쓰지 마세요.
    """
    variables: dict[str, Any] = {}
    for arg, variable, _ in ISSUE_FIELDS:
        value = args.get(arg)
        if arg == "priority" and value in NO_PRIORITY:
            value = None
        variables[variable] = value or None
    return variables


def update_variables(args: Mapping[str, Any]) -> dict[str, Any]:
    """수정이 보낼 GraphQL 변수입니다 (`id` 제외). **그대로 두는 필드는 키째로 뺍니다.**

    GraphQL은 변수에 값이 없으면 입력 객체에서 그 필드를 빼지만, `null`을 주면
    "지워라"가 됩니다. 담당자만 붙이려는 요청에 `projectId: null`이 실리면 이슈가
    프로젝트에서 떨어집니다.

    진위 판정을 쓰면 안 됩니다. `priority=0`은 "우선순위를 지워라", `label_ids=[]`는
    "라벨을 전부 지워라"인데 둘 다 조용히 빠집니다. `assignee_id`·`due_date`·
    `project_id`도 `None`이 "그대로 둠"이라 `is not None`으로 봅니다 — `""`("지워라")까지
    조용히 빠지면 안 됩니다. `state_id`만 지울 수 없어서 빈 값이 "그대로 둠"입니다.

    `create_variables`와 같은 이유로 **검증 전 값에도 안전해야 합니다.**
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
            # `[]`("라벨 전부 지우기")는 그대로 보냅니다. 나머지는 `""`("지워라")을
            # Linear가 이해하는 `null`로 바꿔 보냅니다.
            variables[variable] = value if arg == "label_ids" else value or None
    return variables


def _label_text(node: dict[str, Any]) -> str:
    """`labelIds`가 교체 시맨틱이라 모델이 **전체 목록**을 다시 보내야 합니다.

    그래서 이름만이 아니라 id까지 같이 보여줍니다. id가 없으면 모델이 라벨을 유지하려고
    이름을 그대로 보내고, Linear가 그것을 거절합니다.

    **`이름 · id: <id>` 형식을 씁니다** — `linear_list_teams`·`linear_list_team_options`와
    같은 모양이고, `events._ID_LABEL_PATTERN`이 그 모양만 지우도록 짜여 있습니다.
    `이름(id: <id>)`처럼 붙여 쓰면 그 정규식의 `\\S*id`가 이름까지 함께 삼켜서 SSE
    요약에서 라벨명이 통째로 사라집니다.

    **뒤가 남았으면 반드시 그 사실까지 씁니다** — `LABELS_TRUNCATED`를 보세요.
    """
    nodes = _nodes(node, "labels")
    listed = ", ".join(f"{n['name']} · id: {n['id']}" for n in nodes) if nodes else "없음"
    return listed + LABELS_TRUNCATED if _has_more(node, "labels") else listed


def _write_success(issue: dict[str, Any], verb: str) -> ToolReturn:
    """생성·수정 성공을 `ToolResult`로 만듭니다. `verb`는 `"만들었습니다"`·`"수정했습니다"`.

    **`url`·`identifier`가 없거나 문자열이 아니어도 성공은 성공입니다.** 이 시점엔
    쓰기가 이미 Linear에 반영된 뒤라, 응답 모양 하나로 도구를 실패로 뒤집으면 모델이
    같은 쓰기를 다시 보내 이슈가 둘이 됩니다. 없는 것과 깨진 것을 똑같이 다룹니다 —
    `issue["url"]`처럼 인덱싱하면 키가 빠졌을 때 `KeyError`가 나고, `_linear_tool`이
    그것을 실패 `ToolResult`로 바꿔 정확히 그 중복 쓰기를 부릅니다.

    빠진 것만 빼고 알립니다. `identifier`가 없으면 이슈 이름을 못 대지만, 쓰기가
    끝났다는 사실 자체는 알려야 사용자와 모델이 다시 시도하지 않습니다.
    """
    identifier = issue.get("identifier")
    url = issue.get("url")
    link = url if isinstance(url, str) else None
    named = f"{identifier} 이슈를" if isinstance(identifier, str) and identifier else "이슈를"
    text = f"{named} {verb}"
    return success(text + f": {link}" if link else text, url=link)


def _issue_line(n: dict[str, Any]) -> str:
    """이슈 하나를 한 줄로 씁니다. 식별자 조회와 제목 검색이 같은 모양을 씁니다."""
    return (
        f"- {n['identifier']} {n['title']} ({n['state']['name']}) {n['url']}"
        f" · id: {n['id']} · 라벨: {_label_text(n)}"
    )


def build_list_teams(deps: ChatDeps) -> BaseTool:
    @_linear_tool("linear_list_teams")
    async def linear_list_teams(runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """Linear 팀 목록을 돌려줍니다.

        이슈를 만들기 전에 이 도구로 `team_id`를 고릅니다. 팀이 하나면 그것을 쓰고,
        여럿이면 사용자에게 **이름으로** 물어봅니다. id는 사용자에게 보여주지 않습니다.
        """
        nodes = _nodes(await _query(deps, runtime, TEAMS_QUERY), "teams")
        if not nodes:
            return success("연동된 Linear 워크스페이스에 팀이 없습니다.")
        return success("\n".join(f"- {n['name']} ({n['key']}) · id: {n['id']}" for n in nodes))

    return linear_list_teams


def build_list_team_options(deps: ChatDeps) -> BaseTool:
    @_linear_tool("linear_list_team_options")
    async def linear_list_team_options(
        team_id: str, runtime: ToolRuntime[ChatContext]
    ) -> ToolReturn:
        """팀 하나의 프로젝트·담당자 후보·상태·라벨을 한 번에 돌려줍니다.

        `team_id`는 `linear_list_teams` 결과에서 고릅니다. 이슈를 만들거나 고치기 전에
        이 도구로 `project_id`·`assignee_id`·`state_id`·`label_ids`를 고릅니다.
        후보가 하나면 그것을 쓰고, 여럿이면 사용자에게 **이름으로** 물어봅니다.
        id는 사용자에게 보여주지 않습니다.

        프로젝트는 상태가 함께 나옵니다. `completed`인 프로젝트에는 새 이슈를 넣지 않습니다.

        섹션 끝에 `(뒤는 생략했습니다)`가 있으면 그 목록이 잘린 것입니다. 찾는 이름이
        안 보이면 없다고 단정하지 말고 사용자에게 물어봅니다.
        """
        data = await _query(deps, runtime, TEAM_OPTIONS_QUERY, {"teamId": team_id})
        team = _child(data, "team")
        sections = (
            (
                "프로젝트",
                [f"- {n['name']} ({n['state']}) · id: {n['id']}" for n in _nodes(team, "projects")],
            ),
            ("담당자", [f"- {n['name']} · id: {n['id']}" for n in _nodes(team, "members")]),
            ("상태", [f"- {n['name']} · id: {n['id']}" for n in _nodes(team, "states")]),
            ("라벨", [f"- {n['name']} · id: {n['id']}" for n in _nodes(data, "issueLabels")]),
        )
        parts = [_section(title, lines) for title, lines in sections if lines]
        if not parts:
            return success("그 팀에서 찾은 항목이 없습니다. 프로젝트·담당자 없이 만들 수 있습니다.")
        return success("\n".join(parts))

    return linear_list_team_options


async def _issue_by_identifier(
    deps: ChatDeps, runtime: ToolRuntime[ChatContext], term: str
) -> ToolReturn:
    """`APP-249` 같은 식별자로 이슈 하나를 찾습니다.

    `issue(id:)`는 non-null 타입이라 없는 이슈는 값이 아니라 GraphQL `errors`로 옵니다.
    그 원문(`Entity not found`)을 그대로 보여주지 않고 "못 찾았다"로 통일합니다.
    **`errors`라고 다 없는 이슈는 아닙니다** — `NOT_FOUND_MARKERS`에 안 걸리는 것은
    원문을 그대로 내보냅니다. `Argument Validation Error`처럼 우리 쿼리가 깨진 경우까지
    "그 이슈가 없다"로 바꾸면 진짜 원인이 사라집니다.
    **HTTP 실패도 여기서 안 삼킵니다** — 401을 "그 이슈가 없다"로 바꾸면 사용자가
    만료된 연동을 영영 못 찾습니다. 분류가 안 되는 것은 다시 올려서 `_linear_tool`
    경계가 원문 그대로 내보내게 합니다.
    """
    try:
        data = await _query(deps, runtime, ISSUE_BY_IDENTIFIER_QUERY, {"id": term.upper()})
    except LinearError as exc:
        if any(marker in str(exc).lower() for marker in NOT_FOUND_MARKERS):
            return failure("그 이슈를 찾지 못했습니다.")
        raise
    issue = _child(data, "issue")
    if not issue:
        return failure("그 이슈를 찾지 못했습니다.")
    return success(_issue_line(issue))


def build_search_issues(deps: ChatDeps) -> BaseTool:
    @_linear_tool("linear_search_issues")
    async def linear_search_issues(term: str, runtime: ToolRuntime[ChatContext]) -> ToolReturn:
        """Linear 이슈를 찾습니다.

        `term`이 `APP-249`처럼 팀 키-숫자 식별자 모양이면 그 이슈 하나를 정확히
        찾습니다. 그 모양이 아니면 제목에 `term`이 들어간 이슈를 찾습니다
        (대소문자 구분 없음).

        이슈를 고치기 전에 이 도구로 `issue_id`(UUID)와 **현재 라벨**을 확인합니다.
        라벨을 바꿀 때 현재 라벨을 빠뜨리면 지워집니다.

        **라벨 줄에 `[경고]`가 붙어 있으면 라벨 목록이 잘린 것입니다.** 그때는
        `linear_update_issue`에 `label_ids`를 넣지 마세요. 안 보이는 라벨이 지워집니다.
        라벨을 바꿔야 하는 요청이면 사용자에게 Linear에서 직접 바꿔 달라고 안내하고,
        나머지 필드만 고칩니다.
        """
        if _ISSUE_IDENTIFIER.match(term):
            return await _issue_by_identifier(deps, runtime, term)
        data = await _query(deps, runtime, SEARCH_QUERY, {"term": term})
        nodes = _nodes(data, "issueSearch")
        if not nodes:
            return success("그 제목으로 찾은 이슈가 없습니다.")
        return success("\n".join(_issue_line(n) for n in nodes))

    return linear_search_issues


def build_create_issue(deps: ChatDeps) -> BaseTool:
    @_linear_tool("linear_create_issue")
    async def linear_create_issue(
        team_id: str,
        title: str,
        runtime: ToolRuntime[ChatContext],
        description: str = "",
        project_id: str = "",
        assignee_id: str = "",
        priority: int = 0,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str = "",
    ) -> ToolReturn:
        """Linear 이슈를 만듭니다. **승인이 필요한 도구입니다.**

        `team_id`는 `linear_list_teams`에서, 나머지 id는 전부
        `linear_list_team_options` 결과에서 고릅니다. 프로젝트가 하나면 그것을 붙이고,
        여럿이면 사용자에게 이름으로 물어봅니다. 프로젝트 없이 만들어도 됩니다.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        `-1`(또는 안 넘김)은 `0`과 똑같이 "지정하지 않음"으로 처리됩니다. 그 밖의 값은
        거부됩니다.
        `due_date`는 `2026-08-03` 형식입니다.
        """
        error = _priority_error(priority)
        if error:
            return failure(error)
        data = await _query(
            deps,
            runtime,
            CREATE_MUTATION,
            {
                "teamId": team_id,
                "title": title,
                "description": description,
                # 여섯 필드의 판정은 `create_variables`가 갖습니다 — 승인 카드도 같은
                # 함수를 봐야 카드와 실제로 나가는 요청이 안 어긋납니다.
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
        issue = _child(_child(data, "issueCreate"), "issue")
        if not issue:
            return failure("이슈를 만들지 못했습니다.")
        return _write_success(issue, "만들었습니다")

    return linear_create_issue


def build_update_issue(deps: ChatDeps) -> BaseTool:
    @_linear_tool("linear_update_issue")
    async def linear_update_issue(
        issue_id: str,
        runtime: ToolRuntime[ChatContext],
        assignee_id: str | None = None,
        priority: int = UNCHANGED,
        label_ids: list[str] | None = None,
        state_id: str = "",
        due_date: str | None = None,
        project_id: str | None = None,
    ) -> ToolReturn:
        """Linear 이슈를 고칩니다. **승인이 필요한 도구입니다.**

        `issue_id`는 `linear_search_issues` 결과의 `id`(UUID)입니다. 나머지 id는
        `linear_list_team_options` 결과에서 고릅니다.

        **안 넘긴 값은 그대로 둡니다.** `assignee_id`·`due_date`·`project_id`는 안
        넘기면(기본값) 그대로 두고, **빈 문자열 `""`을 보내면 그 필드를 지웁니다** —
        담당자를 빼거나 마감일·프로젝트를 없애 달라는 요청이 이 모양입니다. `due_date`는
        `2026-08-03` 형식입니다. `state_id`는 지울 수 없습니다 — 이슈는 항상 상태가
        있어야 해서, 안 넘기면 그대로 두고 값을 보내면 그 상태로 바꿉니다.

        **`label_ids`는 전체 목록입니다.** 라벨 하나를 더하려면 `linear_search_issues`가
        보여준 현재 라벨 id를 전부 담고 새 id를 더해서 보냅니다. 새 id만 보내면
        기존 라벨이 지워집니다. **빈 리스트 `[]`를 보내면 라벨을 전부 지웁니다.**

        **`linear_search_issues`의 라벨 줄에 `[경고]`가 있었으면 `label_ids`를 아예
        빼고 부릅니다.** 목록이 잘려 있어서 전체 목록을 만들 수가 없고, 보내면 안 보인
        라벨이 지워집니다. 사용자에게 Linear에서 직접 바꿔 달라고 안내해 주세요.

        `priority`는 `0` 없음, `1` 긴급, `2` 높음, `3` 보통, `4` 낮음입니다.
        **기본값 `-1`(또는 안 넘김)은 그대로 두고, `0`을 보내면 우선순위를 지웁니다.**
        """
        error = _priority_error(priority)
        if error:
            return failure(error)
        # 무엇을 보낼지는 `update_variables`가 정합니다 — 승인 카드도 같은 함수를
        # 봐야 "무엇이 바뀝니다"가 실제로 나가는 요청과 안 어긋납니다.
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
        data = await _query(deps, runtime, UPDATE_MUTATION, {"id": issue_id, **changes})
        issue = _child(_child(data, "issueUpdate"), "issue")
        if not issue:
            return failure("이슈를 수정하지 못했습니다.")
        return _write_success(issue, "수정했습니다")

    return linear_update_issue


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(name="linear.list_teams", kind="read", credential=CREDENTIAL, build=build_list_teams),
    ToolSpec(
        name="linear.list_team_options",
        kind="read",
        credential=CREDENTIAL,
        build=build_list_team_options,
    ),
    ToolSpec(
        name="linear.search_issues", kind="read", credential=CREDENTIAL, build=build_search_issues
    ),
    ToolSpec(
        name="linear.create_issue", kind="write", credential=CREDENTIAL, build=build_create_issue
    ),
    ToolSpec(
        name="linear.update_issue", kind="write", credential=CREDENTIAL, build=build_update_issue
    ),
)
