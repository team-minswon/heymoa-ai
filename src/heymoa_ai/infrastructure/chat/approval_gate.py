"""쓰기 도구 승인 게이트.

**실행 노드에서 봅니다.** 바인딩 단계에 걸면 모델이 이름을 지어내 부르는 경로로
우회됩니다 (APP-108 리뷰).
"""

from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.messages.tool import ToolCall
from langgraph.types import interrupt

from heymoa_ai.infrastructure.chat.tools.registry import WRITE_TOOLS, contract_name
from heymoa_ai.infrastructure.chat.tools.spec import ToolSpec  # noqa: F401 — 재수출 아님
from heymoa_ai.infrastructure.tsid import tsid

__all__ = ["ApprovalRequest", "approve", "needs_approval", "summarize"]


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
    id가 겹치면 현재 대기가 그 승인으로 풀립니다 — 유저가 지금 카드를 안 봤는데 쓰기 도구가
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


def summarize(call: ToolCall) -> str:
    """승인 카드에 뜨는 한 줄입니다. 인자를 통째로 보여주면 카드가 읽히지 않습니다."""
    args = call["args"] or {}
    title = args.get("title") or args.get("term") or ""
    name = contract_name(call["name"])
    return f"{name}: {title}" if title else name
