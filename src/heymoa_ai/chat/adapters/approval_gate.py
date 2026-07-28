"""쓰기 도구 승인 게이트.

**실행 노드에서 봅니다.** 바인딩 단계에 걸면 모델이 이름을 지어내 부르는 경로로
우회됩니다 (APP-108 리뷰).
"""

import logging
from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.messages.tool import ToolCall
from langgraph.types import interrupt

# 카드가 Linear 도구 이름을 이미 알고 있어서 provider를 직접 가리킵니다. 필드 판정을
# 여기서 다시 구현하지 않으려면 그 판정을 가진 모듈을 봐야 합니다 (`ISSUE_FIELDS` 설명).
from heymoa_ai.chat.adapters.tools.providers.linear import (
    ISSUE_FIELDS,
    create_variables,
    update_variables,
)
from heymoa_ai.chat.adapters.tools.registry import WRITE_TOOLS, contract_name
from heymoa_ai.chat.adapters.tools.spec import ToolSpec  # noqa: F401 — 재수출 아님
from heymoa_ai.chat.adapters.tsid import tsid

__all__ = ["ApprovalRequest", "approve", "needs_approval", "summarize"]

logger = logging.getLogger(__name__)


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


TITLE_CHARS = 60
"""카드에 실을 제목 길이입니다. 카드는 한 줄이고, 여기 오는 제목은 아직 검증 전이라
길이 제한이 없습니다."""


def summarize(call: ToolCall) -> str:
    """승인 카드에 뜨는 한 줄입니다. 인자를 통째로 보여주면 카드가 읽히지 않습니다.

    **방어적으로 쓰여 있습니다. 타입을 가정하는 코드로 되돌리지 마세요** — 같은 함수가
    리뷰 네 회차를 같은 이유로 돌아왔습니다. 두 가지가 겹칩니다.

    1. `args`는 모델이 만든 **아직 검증 안 된 JSON**입니다. JSON schema 검증도 Pydantic
       변환도 도구가 실제로 실행될 때에야 돕니다. `title`이 `{"text": "제목"}`으로,
       `priority`가 `"2"`·`2.0`으로 올 수 있습니다.
    2. 이 함수는 도구 실행 **전에** 돌아서 `_linear_tool` 경계 밖입니다. 예외가 새면
       승인 카드 대신 턴이 `INTERNAL`로 죽습니다.

    그래서 어떤 JSON이 와도 문자열을 돌려주고 절대 안 던집니다. 필드 판정도 값의 파이썬
    타입으로 하지 않습니다 — Pydantic이 곧 바꿀 값이라 카드와 실제로 나가는 요청이
    어긋납니다(`"2"`를 안 보여준 채 우선순위 2가 나갔습니다). "이 필드를 건드리나"는
    `linear.py`의 `update_variables`·`create_variables`, 곧 **도구가 요청을 만들 때 쓰는
    바로 그 함수**에게 물어봅니다.

    **이 함수의 출력은 `events._redact_ids`를 안 거칩니다.** `approve()`가 만든
    `interrupt()` payload와 `ToolStarted.summary`로 그대로 나갑니다 — 마스킹은
    `_finished`가 도구 **결과**에만 겁니다. 그래서 여기서 UUID를 안 실어야 합니다.
    """
    name = contract_name(call["name"])
    try:
        return _card(name, call)
    except (TypeError, AttributeError, LookupError):
        # 위 규칙을 지켜도 새 필드 하나가 다시 뚫을 자리입니다. 카드를 도구 이름만으로
        # 줄일지언정 턴은 살립니다. traceback은 남겨서 우리 결함을 못 보게 되지 않게 합니다.
        logger.exception("승인 카드 요약을 만들지 못했습니다: tool=%s", name)
        return name


def _card(name: str, call: ToolCall) -> str:
    """`summarize`의 본문입니다. 어떤 값이 와도 판정과 렌더가 예외를 안 내야 합니다."""
    raw = call["args"]
    args: dict[str, Any] = raw if isinstance(raw, dict) else {}
    if call["name"] == "linear_update_issue":
        # `title`도 `term`도 없는 도구입니다. 아래 아무것도 안 하면 카드에 도구 이름만
        # 떠서, 사용자가 라벨을 통째로 갈아치우는 쓰기를 이름만 보고 승인합니다.
        # id 값 대신 **바뀌는 필드 이름**을 이어 붙입니다.
        changes = update_variables(args)
        return _line(name, [label for _, variable, label in ISSUE_FIELDS if variable in changes])
    title = _one_line(args.get("title") or args.get("term"))
    if call["name"] == "linear_create_issue":
        # 생성도 담당자·우선순위 등 같은 여섯 필드를 받습니다. title만 보여주면
        # 사용자가 못 본 담당자·우선순위를 승인하게 됩니다 — 제목은 그대로 두고
        # 지정한 필드 이름을 이어 붙입니다.
        values = create_variables(args)
        fields = [label for _, variable, label in ISSUE_FIELDS if values[variable] is not None]
        return _line(name, ([title] if title else []) + fields)
    return _line(name, [title] if title else [])


def _line(name: str, parts: list[str]) -> str:
    return f"{name}: {', '.join(parts)}" if parts else name


def _one_line(value: Any) -> str:
    """무엇이 와도 카드 한 줄에 들어가는 문자열로 만듭니다.

    문자열이 아닌 제목(`{"text": "제목"}`·리스트)도 그대로 보여줍니다. 승인하는 사람이
    무엇을 승인하는지는 봐야 하고, 모양이 이상하다는 것도 정보입니다.
    """
    return " ".join(str(value).split())[:TITLE_CHARS] if value else ""
