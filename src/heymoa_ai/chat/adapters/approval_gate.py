"""쓰기 도구 승인 게이트.

**실행 노드에서 봅니다.** 바인딩 단계에 걸면 모델이 이름을 지어내 부르는 경로로
우회됩니다 (APP-108 리뷰).
"""

from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.messages.tool import ToolCall
from langgraph.types import interrupt

from heymoa_ai.chat.adapters.tools.registry import WRITE_TOOLS, contract_name
from heymoa_ai.chat.adapters.tools.spec import ToolSpec  # noqa: F401 — 재수출 아님
from heymoa_ai.chat.adapters.tsid import tsid

__all__ = ["ISSUE_FIELDS", "ApprovalRequest", "approve", "needs_approval", "summarize"]


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """승인 카드 하나입니다. **checkpoint에 dict로 영속화됩니다.**

    그래서 `interrupt()`에는 `asdict()`로 풀어 넣고, 읽을 때 `of()`로 되돌립니다.
    필드를 지우거나 이름을 바꾸면 배포 순간 대기 중이던 승인이 재개될 때 깨집니다.
    """

    approvalId: str  # noqa: N815 — 계약이 정한 wire 이름입니다
    toolCallId: str  # noqa: N815 — 계약이 정한 wire 이름입니다
    tool: str
    summary: str

    @classmethod
    def of(cls, payload: dict[str, Any]) -> "ApprovalRequest":
        """checkpoint에서 꺼낸 payload를 되돌립니다. 없는 키는 빈 문자열로 둡니다."""
        return cls(
            approvalId=str(payload.get("approvalId", "")),
            toolCallId=str(payload.get("toolCallId", "")),
            tool=str(payload.get("tool", "")),
            summary=str(payload.get("summary", "")),
        )


def needs_approval(call: ToolCall) -> bool:
    return call["name"] in WRITE_TOOLS


def approve(call: ToolCall) -> bool:
    """**도구 실행보다 앞에 있어야 합니다.** 뒤에 두면 이미 이슈가 생긴 뒤에 승인을 묻습니다.

    `approvalId`를 여기서 만들어 payload에 담습니다 — 재개가 다른 HTTP 요청이라
    메모리에만 두면 못 찾습니다.

    **tool_call id를 그대로 쓰면 안 됩니다.** 같은 chat에서 지난 턴의 카드가 늦게 눌렸을 때
    id가 겹치면 현재 대기가 그 승인으로 풀립니다 — 사용자가 지금 카드를 안 봤는데 쓰기 도구가
    돕니다. 재개 때 이 값이 다시 계산되지만 `interrupt()`가 저장된 결정을 돌려줘서 payload는
    무시됩니다.

    13자 TSID인 이유는 server 승인 API path와 공유 챗봇 조회에 공개 식별자로 노출되기
    때문입니다 (계약 `^[0-9A-HJKMNP-TV-Z]{13}$`). 13자가 아니면 server가 승인 row 등록을
    건너뜁니다.
    """
    request = ApprovalRequest(
        approvalId=tsid(),
        toolCallId=str(call["id"]),
        # 계약 이름으로 되돌립니다. 모델은 밑줄 이름을 보지만 server·web은 점 이름을 압니다.
        tool=contract_name(call["name"]),
        summary=summarize(call),
    )
    return bool(interrupt(asdict(request)) == "APPROVED")


ISSUE_FIELDS: tuple[tuple[str, str], ...] = (
    ("assignee_id", "담당자"),
    ("priority", "우선순위"),
    ("label_ids", "라벨"),
    ("state_id", "상태"),
    ("due_date", "마감일"),
    ("project_id", "프로젝트"),
)
"""`linear_update_issue`·`linear_create_issue`가 같이 쓰는 인자 이름입니다 →
승인 카드에 보여줄 한글 이름. 두 도구 다 같은 여섯 필드로 담당자·우선순위·라벨·
마감일 등을 지정할 수 있어서, 카드도 같은 이름 목록을 씁니다."""


def summarize(call: ToolCall) -> str:
    """승인 카드에 뜨는 한 줄입니다. 인자를 통째로 보여주면 카드가 읽히지 않습니다.

    **이 함수의 출력은 `events._redact_ids`를 안 거칩니다.** `approve()`가 만든
    `interrupt()` payload와 `ToolStarted.summary`로 그대로 나갑니다 — 마스킹은
    `_finished`가 도구 **결과**에만 겁니다. 그래서 여기서 UUID를 안 실어야 합니다.
    """
    args = call["args"] or {}
    name = contract_name(call["name"])
    if call["name"] == "linear_update_issue":
        # `title`도 `term`도 없는 도구입니다. 아래 아무것도 안 하면 카드에 도구 이름만
        # 떠서, 사용자가 라벨을 통째로 갈아치우는 쓰기를 이름만 보고 승인합니다.
        # id 값 대신 **바뀌는 필드 이름**을 이어 붙입니다.
        fields = [label for key, label in ISSUE_FIELDS if _update_sets(args, key)]
        return f"{name}: {', '.join(fields)}" if fields else name
    title = args.get("title") or args.get("term") or ""
    if call["name"] == "linear_create_issue":
        # 생성도 담당자·우선순위 등 같은 여섯 필드를 받습니다. title만 보여주면
        # 사용자가 못 본 담당자·우선순위를 승인하게 됩니다 — 제목은 그대로 두고
        # 지정한 필드 이름을 이어 붙입니다.
        fields = [label for key, label in ISSUE_FIELDS if _create_sets(args, key)]
        parts = ([title] if title else []) + fields
        return f"{name}: {', '.join(parts)}" if parts else name
    return f"{name}: {title}" if title else name


def _update_sets(args: dict[str, Any], key: str) -> bool:
    """`linear_update_issue`가 GraphQL 변수를 조립할 때와 **같은 판정**입니다.

    `priority`는 `-1`이 "그대로 둠"이고 `0`은 "지움"이라 변경입니다. `label_ids`·
    `assignee_id`·`due_date`·`project_id`는 `None`이 "그대로 둠"이고 빈 값(`""`·`[]`)이
    "지움"이라 변경입니다. `state_id`만 빈 문자열이 "그대로 둠"이라 진위 판정을 그대로
    씁니다. 나머지에 진위 판정을 쓰면 지우는 요청이 카드에서 사라집니다.
    """
    if key not in args:
        return False
    value = args[key]
    if key == "priority":
        return bool(value != -1)
    if key == "state_id":
        return bool(value)
    return value is not None


def _create_sets(args: dict[str, Any], key: str) -> bool:
    """`linear_create_issue`가 GraphQL 변수를 조립할 때와 **같은 판정**입니다.

    생성에는 "그대로 둠"이 없습니다 — 새 이슈라 지울 기존 값도 없어서, 값이 있으면
    (진위 판정) 곧 그 필드를 지정한 것입니다. `priority`만 `0`과 `-1` 둘 다 "지정
    안 함"이라 그 밖의 양수만 셉니다.
    """
    value = args.get(key)
    if key == "priority":
        return isinstance(value, int) and value > 0
    return bool(value)
