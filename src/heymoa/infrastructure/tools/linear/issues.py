"""이슈 검색·생성·수정 도구. 고치기 사슬은 `search_issues` → `update_issue`입니다.

GraphQL 문서와 변수 판정은 `external/linear/issues.py`에 있습니다. 여기 있는 것은
모델에게 보이는 선언, 결과 렌더, 승인 카드입니다.
"""

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool

from heymoa.infrastructure.external.http import FailureError
from heymoa.infrastructure.external.linear import CREDENTIAL, issues, options
from heymoa.infrastructure.external.linear.client import has_more, nodes
from heymoa.infrastructure.tools.boundary import ToolReturn, external_tool
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa.cards import BEFORE, NAMED
from heymoa.infrastructure.tools.heymoa.names import short_name
from heymoa.infrastructure.tools.result import failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import to_one_line
from heymoa.infrastructure.turn_context import AgentContext

__all__ = [
    "build_create_issue",
    "build_search_issues",
    "build_update_issue",
    "card_create_issue",
    "card_update_issue",
    "read_issue",
    "read_names",
    "summarize_create_issue",
    "summarize_update_issue",
]

_LOGGER = logging.getLogger(__name__)

PRIORITIES = "0 없음, 1 긴급, 2 높음, 3 보통, 4 낮음"

NOT_FOUND = "그 이슈를 찾지 못했습니다."

LABELS_TRUNCATED = (
    " · [경고] 라벨이 더 있는데 목록이 여기서 잘렸습니다."
    " 안 보이는 라벨이 있으므로 **이 이슈에는 label_ids를 절대 보내지 마세요** —"
    " 보내면 여기 안 적힌 라벨이 지워집니다."
    " 라벨을 바꿔야 하면 사용자에게 Linear에서 직접 바꿔 달라고 안내해 주세요."
)
"""상한을 올리는 것으로는 못 막습니다. `labelIds`가 교체 시맨틱이라 못 본 라벨이
하나라도 있으면 "전체 목록"이 전체가 아닙니다. 그래서 경고가 아니라 금지로 씁니다."""


def build_search_issues(deps: ToolDeps) -> BaseTool:
    @external_tool("linear_search_issues")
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
        token = runtime.context.token(CREDENTIAL)
        if issues.ISSUE_IDENTIFIER.match(term):
            issue = await issues.issue_by_identifier(deps.external, token, term)
            return succeeded_with(_issue_line(issue)) if issue else failed_with(NOT_FOUND)
        found = await issues.search_by_title(deps.external, token, term)
        if not found:
            return succeeded_with("그 제목으로 찾은 이슈가 없습니다.", found=0)
        return succeeded_with("\n".join(_issue_line(n) for n in found), found=len(found))

    return linear_search_issues


def _replay_key(
    chat_id: str, team_id: str, title: str, description: str, fields: Mapping[str, Any]
) -> str:
    """같은 채팅의 같은 내용은 같은 키입니다. 호출 id 로 만들면 끊긴 쓰기를 사용자가 재승인할 때
    모델이 새 호출을 내서 키가 달라지고, Linear 가 거절하지 않아 이슈가 둘 생깁니다.

    같은 채팅에서 내용이 똑같은 이슈를 일부러 두 번 만들 수는 없습니다. 모델이 사용자에게 알리고,
    내용을 바꾸면 만들어집니다.
    """
    content = json.dumps(
        [team_id, title, description, dict(fields)], sort_keys=True, ensure_ascii=False
    )
    return f"{chat_id}:{hashlib.sha256(content.encode()).hexdigest()}"


def build_create_issue(deps: ToolDeps) -> BaseTool:
    @external_tool("linear_create_issue", writes_allowed=deps.external_writes)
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
            return failed_with(error)
        fields = {
            "assignee_id": assignee_id,
            "priority": priority,
            "label_ids": label_ids,
            "state_id": state_id,
            "due_date": due_date,
            "project_id": project_id,
        }
        issue = await issues.create_issue(
            deps.external,
            runtime.context.token(CREDENTIAL),
            replay_key=_replay_key(
                runtime.context.turn.chat_id, team_id, title, description, fields
            ),
            team_id=team_id,
            title=title,
            description=description,
            fields=fields,
        )
        if not issue:
            return failed_with("이슈를 만들지 못했습니다.")
        return _write_success(
            issue, "만들었습니다", template=deps.phrases.get("code/chat/card/linear-created")
        )

    return linear_create_issue


def build_update_issue(deps: ToolDeps) -> BaseTool:
    @external_tool("linear_update_issue", writes_allowed=deps.external_writes)
    async def linear_update_issue(
        issue_id: str,
        runtime: ToolRuntime[AgentContext],
        assignee_id: str | None = None,
        priority: int = issues.UNCHANGED,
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
            return failed_with(error)
        changes = issues.update_variables(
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
            return failed_with("바꿀 내용이 없습니다. 무엇을 바꿀지 알려 주세요.")
        issue = await issues.update_issue(
            deps.external, runtime.context.token(CREDENTIAL), issue_id, changes
        )
        if not issue:
            return failed_with("이슈를 수정하지 못했습니다.")
        return _write_success(
            issue, "수정했습니다", template=deps.phrases.get("code/chat/card/linear-updated")
        )

    return linear_update_issue


def summarize_search_issues(args: Mapping[str, Any]) -> str:
    """★ **시제를 안 씁니다.** 이 한 줄은 도는 동안과 끝난 뒤 **양쪽에서** 그대로 서 있습니다
    (`tool_call_result` 는 조회 결과 본문을 안 싣습니다). 「…하는 중」이면 체크 표시가 붙은
    완료된 줄에 「검색 중」이 남습니다. 도는지 끝났는지는 web 의 빛과 점이 말합니다."""
    term = to_one_line(args.get("term"))
    return (
        f'{card_text("code/chat/card/linear-search", "Linear 이슈 검색")} · "{term}"'
        if term
        else card_text("code/chat/card/linear-search", "Linear 이슈 검색")
    )


def summarize_create_issue(args: Mapping[str, Any]) -> str:
    variables = issues.create_variables(args)
    fields = [
        card_text(f"code/chat/card/linear-field/{variable}", label)
        for _, variable, label in issues.ISSUE_FIELDS
        if variables.get(variable) is not None
    ]
    title = to_one_line(args.get("title"))
    return _summary(
        card_text("code/chat/card/linear-create", "Linear 이슈 만들기"),
        ([title] if title else []) + fields,
    )


def summarize_update_issue(args: Mapping[str, Any]) -> str:
    variables = issues.update_variables(args)
    fields = [
        card_text(f"code/chat/card/linear-field/{variable}", label)
        for _, variable, label in issues.ISSUE_FIELDS
        if variable in variables
    ]
    return _summary(card_text("code/chat/card/linear-update", "Linear 이슈 고치기"), fields)


def _summary(what: str, parts: list[str]) -> str:
    """★ **계약 이름을 안 쓴다.** 이 줄은 승인 카드의 「무엇을 승인하나」다 — 사람에게
    동의를 구하는 자리에 `linear.create_issue` 같은 함수 이름이 서 있으면 안 된다.
    조회 도구의 한 줄과 같은 모양(이름 · 무엇)으로 맞춘다."""
    return f"{what} · {', '.join(parts)}" if parts else what


def _priority_error(priority: int) -> str | None:
    """범위 밖 값을 조용히 버리면 부분 실패가 성공으로 보입니다. HTTP 호출 전에 봅니다."""
    if priority == issues.UNCHANGED or 0 <= priority <= 4:
        return None
    return (
        f"priority 값이 올바르지 않습니다: {priority}. {PRIORITIES} 중 하나로 다시 시도해 주세요."
    )


def _label_text(node: dict[str, Any]) -> str:
    """라벨을 `이름 · id: <id>` 모양으로 씁니다.

    `labelIds`가 교체 시맨틱이라 모델이 전체 목록을 다시 보내야 하고, id가 없으면
    이름을 보내서 거절당합니다. 뒤가 남았으면 그 사실까지 반드시 씁니다.
    """
    found = nodes(node, "labels")
    listed = ", ".join(f"{n['name']} · id: {n['id']}" for n in found) if found else "없음"
    return listed + LABELS_TRUNCATED if has_more(node, "labels") else listed


def _issue_line(node: dict[str, Any]) -> str:
    return (
        f"- {node['identifier']} {node['title']} ({node['state']['name']}) {node['url']}"
        f" · id: {node['id']} · 라벨: {_label_text(node)}"
    )


def _write_success(issue: dict[str, Any], verb: str, *, template: str | None = None) -> ToolReturn:
    """생성·수정 성공을 만듭니다.

    `url`·`identifier`가 없거나 문자열이 아니어도 성공은 성공입니다. 이 시점엔
    쓰기가 이미 반영된 뒤라, 응답 모양 하나로 실패로 뒤집으면 모델이 같은 쓰기를
    다시 보내 이슈가 둘이 됩니다. 빠진 것만 빼고 알립니다.
    """
    identifier = issue.get("identifier")
    url = issue.get("url")
    link = url if isinstance(url, str) else None
    named = f"{identifier} 이슈를" if isinstance(identifier, str) and identifier else "이슈를"
    text = (
        template.format(
            identifier=identifier if isinstance(identifier, str) and identifier else "Issue"
        )
        if template
        else f"{named} {verb}"
    )
    return succeeded_with(text + f": {link}" if link else text, url=link)


# 승인 카드 ----------------------------------------------------------------------------------------
# 모델 인자는 전부 id 라 카드 전에 팀·담당·상태·프로젝트·라벨의 이름과 고칠 이슈의 지금 값을 읽습니다.
# 이름은 보여 주기 위한 것이라 못 읽어도 쓰기를 막지 않습니다 — 못 읽은 칸은 「지정」으로 섭니다.

_PRIORITY_NAMES = {0: "없음", 1: "긴급", 2: "높음", 3: "보통", 4: "낮음"}


async def read_issue(args: Mapping[str, Any], deps: ToolDeps, context: AgentContext) -> Any:
    """고칠 이슈의 지금 값입니다. 못 읽으면 빈 값이고, 카드는 새 값만 적습니다."""
    issue_id = args.get("issue_id")
    if not isinstance(issue_id, str) or not issue_id:
        return {}
    try:
        found = await issues.issue_state(deps.external, context.token(CREDENTIAL), issue_id)
    except FailureError as error:
        _LOGGER.info("Linear 이슈의 지금 값을 못 읽었습니다: %s", type(error).__name__)
        return {}
    return found or {}


async def read_names(
    args: Mapping[str, Any], before: Any, deps: ToolDeps, context: AgentContext
) -> dict[str, str]:
    """팀과 그 팀의 담당·상태·프로젝트·라벨 id → 이름입니다. 못 읽은 것은 빠집니다."""
    current = before if isinstance(before, Mapping) else {}
    team = current.get("team")
    team_id = args.get("team_id") or (team.get("id") if isinstance(team, Mapping) else None)
    if not isinstance(team_id, str) or not team_id:
        return {}
    token = context.token(CREDENTIAL)
    try:
        teams = await options.list_teams(deps.external, token)
        found = await options.team_options(deps.external, token, team_id)
    except FailureError as error:
        _LOGGER.info("Linear 이름을 못 읽었습니다: %s", type(error).__name__)
        return {}
    rows = [*teams, *(row for each in found.values() for row in each)]
    return {
        str(row["id"]): short_name(str(row["name"]))
        for row in rows
        if isinstance(row, Mapping) and row.get("id") and row.get("name")
    }


def card_create_issue(args: Mapping[str, Any]) -> dict[str, Any] | None:
    if NAMED not in args:
        return None
    names = args.get(NAMED) or {}
    team = {
        "label": card_text("code/chat/card/team", "팀"),
        "value": names.get(str(args.get("team_id")), card_text("code/chat/card/specified", "지정")),
    }
    sent = {key: each for key, each in issues.create_variables(args).items() if each is not None}
    card = _card(card_text("code/chat/card/linear-create", "Linear 이슈 만들기"), sent, names, {})
    card["fields"].insert(0, team)
    if title := to_one_line(args.get("title")):
        card["target"] = title
    if isinstance(description := args.get("description"), str) and description.strip():
        card["body"] = {
            "label": card_text("code/chat/card/description", "설명"),
            "text": description,
        }
    return card


def card_update_issue(args: Mapping[str, Any]) -> dict[str, Any] | None:
    """바꾸는 칸마다 지금 값 → 새 값입니다. 지금 값을 못 읽었으면 새 값만 적습니다."""
    if NAMED not in args:
        return None
    given = args.get(BEFORE)
    current: Mapping[str, Any] = given if isinstance(given, Mapping) else {}
    card = _card(
        card_text("code/chat/card/linear-update", "Linear 이슈 고치기"),
        issues.update_variables(args),
        args.get(NAMED) or {},
        current,
    )
    if target := issue_name(current):
        card["target"] = target
    return card


def _card(
    title: str, variables: Mapping[str, Any], names: Mapping[str, str], current: Mapping[str, Any]
) -> dict[str, Any]:
    fields = []
    for _, variable, label in issues.ISSUE_FIELDS:
        label = card_text(f"code/chat/card/linear-field/{variable}", label)
        if variable not in variables:
            continue
        after = _shown(variable, variables[variable], names)
        if current:
            before = _shown(variable, _current(current, variable), names)
            fields.append({"label": label, "before": before, "after": after})
        else:
            fields.append({"label": label, "value": after})
    return {"title": title, "fields": fields}


def issue_name(current: Any) -> str:
    """「APP-12 로그인 버그」 꼴의 이름입니다. 못 읽었으면 빈 글입니다."""
    if not isinstance(current, Mapping):
        return ""
    return to_one_line(f"{current.get('identifier') or ''} {current.get('title') or ''}")


def _current(issue: Mapping[str, Any], variable: str) -> Any:
    """이슈의 지금 값을 보낼 변수와 같은 모양(id·값)으로 꺼냅니다."""
    nested = {"assigneeId": "assignee", "stateId": "state", "projectId": "project"}
    if variable in nested:
        node = issue.get(nested[variable])
        return node.get("id") if isinstance(node, Mapping) else None
    if variable == "labelIds":
        return [row["id"] for row in nodes(dict(issue), "labels")]
    return issue.get(variable)


def _shown(variable: str, value: Any, names: Mapping[str, str]) -> str:
    if variable == "priority":
        return (
            card_text(f"code/chat/card/priority/{value}", _PRIORITY_NAMES.get(value, "없음"))
            if isinstance(value, int) and value in _PRIORITY_NAMES
            else card_text("code/chat/card/none", "없음")
        )
    if variable == "dueDate":
        return str(value) if value else card_text("code/chat/card/none", "없음")
    if variable == "labelIds":
        listed = [
            names.get(
                str(each), card_text("code/chat/card/unknown-label", "이름을 확인하지 못한 라벨")
            )
            for each in value or ()
        ]
        return ", ".join(listed) or card_text("code/chat/card/none", "없음")
    return (
        names.get(str(value), card_text("code/chat/card/specified", "지정"))
        if value
        else card_text("code/chat/card/none", "없음")
    )
