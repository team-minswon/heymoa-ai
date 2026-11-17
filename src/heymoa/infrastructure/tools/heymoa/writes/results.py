"""heymoa 쓰기가 성공했을 때 모델에게 주는 결과와 단계 카드에 서는 한 줄을 씁니다."""

from collections.abc import Mapping, Sequence
from string import Formatter
from typing import Any

from heymoa.infrastructure.server.agent_api import WriteOutcome
from heymoa.infrastructure.tools.heymoa.names import ID_FIELDS, NAME_CHARS
from heymoa.infrastructure.tools.heymoa.writes.ops import WriteOp

__all__ = ["OVERWRITTEN", "render_result", "shown_result", "subject_of"]

OVERWRITTEN = (
    "승인 뒤 누군가 바꾼 값을 덮어썼습니다: {fields}. 답에서 사용자에게 이 사실을 알립니다."
)


def render_result(op: WriteOp, outcome: WriteOutcome) -> str:
    lines = [op.done]
    if outcome.target_kind:
        lines.append(f"바뀐 것: {outcome.target_kind} {outcome.target_id}")
    if outcome.items:
        lines.append(_batch_line(outcome.items))
    if outcome.overwritten:
        lines.append(OVERWRITTEN.format(fields=", ".join(outcome.overwritten)))
    return "\n".join(lines)


_FIELDS = {
    "title": "제목",
    "content": "내용",
    "due": "기한",
    "assignee": "담당",
    "taskStatus": "상태",
    "included": "검토본 포함",
}
"""덮어쓴 필드를 사용자에게 말할 때의 이름입니다."""


def shown_result(
    op: WriteOp, outcome: WriteOutcome, subject: str, *, phrases: Mapping[str, str] | None = None
) -> str:
    """단계 카드에 서는 사용자용 결과 한 줄을 만듭니다. id 없이 대상 이름으로 말합니다."""
    phrases = phrases or {}
    done = phrases.get(
        f"code/chat/card/heymoa-done/{op.name}", op.done.removesuffix("습니다.") + "어요."
    )
    line = (f"‘{subject}’ " if subject else "") + done
    if outcome.items:
        line += f" ({_batch_line(outcome.items, phrases=phrases)})"
    if outcome.overwritten:
        fields = ", ".join(
            phrases.get(f"code/chat/card/heymoa-label/{each}", _FIELDS.get(each, each))
            for each in outcome.overwritten
        )
        line += phrases.get(
            "code/chat/card/overwritten", " 승인 뒤 다른 사람이 바꾼 {fields}을(를) 덮어썼어요."
        ).format(fields=fields)
    return line


def subject_of(op: WriteOp, ids: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """결과 한 줄의 대상 이름을 꺼냅니다. 만드는 쓰기는 새 내용, 고치는 쓰기는 경로 대상의 이름입니다."""
    if op.method == "POST":
        for key in ("title", "content", "display_name"):
            text = ids.get(key)
            if isinstance(text, str) and text.strip():
                flat = " ".join(text.split())
                return flat if len(flat) <= NAME_CHARS else flat[: NAME_CHARS - 1] + "…"
    fields = [name for _, name, _, _ in Formatter().parse(op.path) if name in ID_FIELDS]
    for field in reversed(fields):
        name = names.get(str(ids.get(field)))
        if name:
            return name
    return ""


def _batch_line(
    items: Sequence[Mapping[str, Any]], *, phrases: Mapping[str, str] | None = None
) -> str:
    """일괄 쓰기의 항목별 결과를 씁니다."""
    phrases = phrases or {}
    refused = [
        phrases.get("code/chat/card/batch-refused-item", "{index}번({code})").format(
            index=index, code=_code(each)
        )
        for index, each in enumerate(items, start=1)
        if not 200 <= int(each.get("status") or 0) < 300
    ]
    head = phrases.get("code/chat/card/batch-count", "{done}건 중 {applied}건 반영").format(
        done=len(items), applied=len(items) - len(refused)
    )
    return (
        head
        + phrases.get("code/chat/card/batch-refused", ", 거절: {items}").format(
            items=", ".join(refused)
        )
        if refused
        else head
    )


def _code(item: Mapping[str, Any]) -> str:
    body = item.get("body")
    error = body.get("error") if isinstance(body, Mapping) else None
    code = error.get("code") if isinstance(error, Mapping) else None
    return str(code or item.get("status"))
