"""heymoa 쓰기의 승인 카드입니다. **카드는 실제로 보낼 요청에서 만듭니다.**

모델 인자를 따로 읽어 카드를 쓰면 카드와 요청이 갈라집니다(빠진 칸, 잘린 글, 기본값). 그래서 도구가 실행 때
쓰는 것과 같은 인자 검증·본문 조립(`WriteOp.body`)을 거친 요청 본문을 칸마다 빠짐없이 그대로 적습니다.
글을 자르지 않고, 일괄 쓰기는 항목마다, 메일은 받는 사람과 본문 전문을 적습니다. 모양은 계약의
`tool_approval_request.card`(제목·대상·경고·줄·본문)이고, `summary` 는 그 한 줄 요약입니다.

id 칸(`names.ID_FIELDS`)의 값은 카드 전에 읽은 이름으로 적습니다. 사람은 id 로 대상을 알아보지 못합니다.
이름을 못 읽은 id 는 일반 명사로 적고, id 는 모델 쪽 결과에만 남깁니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from string import Formatter
from typing import Any

from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.heymoa.names import ID_FIELDS, UNNAMED, short_name, tail_of
from heymoa.infrastructure.tools.heymoa.writes import WriteOp

__all__ = ["BEFORE", "CARDS", "NAMED", "CardSpec", "card_of", "summary_of", "title_of"]

BEFORE = "_before"
"""승인 노드가 카드에만 얹는 칸입니다. 카드 전에 읽은 값이고, 도구는 같은 값을 state 에서 읽습니다."""

NAMED = "_names"
"""승인 노드가 카드에만 얹는 칸입니다. 카드 전에 읽은 id → 이름입니다. 없으면 단계 줄이라 머리줄만 씁니다."""

RECIPIENTS = "recipients"
"""메일 받는 사람의 이름입니다. 카드 전에 읽어 카드에 적고, 명단은 요청의 `expectedUserIds` 로도 갑니다."""


@dataclass(frozen=True, slots=True)
class CardSpec:
    """도구 하나의 카드 선언입니다. 본문에서 줄을 만드는 일은 `card_of` 하나가 합니다."""

    title: str
    warning: str | None = None
    """되돌릴 수 없거나 빠지는 사람이 생기는 쓰기의 경고입니다."""
    roster: str | None = None
    """명단을 통째로 바꾸는 본문 칸입니다. 바뀌기 전 명단과 견줘 든·빠진·남은 이름으로 적습니다."""


_ROSTER_LABELS = {"userIds": "참석 멤버", "guestIds": "손님 참석자"}

CARDS: Mapping[str, CardSpec] = {
    "heymoa_create_note": CardSpec("회의록 만들기"),
    "heymoa_update_note": CardSpec("회의록 제목 바꾸기"),
    "heymoa_replace_note_participants": CardSpec(
        "참석 멤버 바꾸기", "목록에 없는 멤버는 빠집니다", roster="userIds"
    ),
    "heymoa_create_note_guest_participant": CardSpec("손님 참석자 더하기"),
    "heymoa_replace_note_guest_participants": CardSpec(
        "손님 참석자 바꾸기", "목록에 없는 손님은 빠집니다", roster="guestIds"
    ),
    "heymoa_create_review_item": CardSpec("검토 항목 더하기"),
    "heymoa_update_review_item": CardSpec("검토 항목 바꾸기"),
    "heymoa_batch_update_review_items": CardSpec("검토 항목 한 번에 바꾸기"),
    "heymoa_create_task": CardSpec("할 일 만들기"),
    "heymoa_update_task": CardSpec("할 일 바꾸기"),
    "heymoa_batch_create_tasks": CardSpec("할 일 한 번에 만들기"),
    "heymoa_batch_update_tasks": CardSpec("할 일 한 번에 바꾸기"),
    "heymoa_assign_speakers": CardSpec("화자 지정"),
    "heymoa_assign_speaker_label": CardSpec("화자 지정"),
    "heymoa_assign_segment_speaker": CardSpec("발언 화자 바꾸기"),
    "heymoa_mark_notification_read": CardSpec("알림을 읽음으로 표시"),
    "heymoa_send_note_result_mail": CardSpec(
        "회의 결과 메일 보내기", "보낸 메일은 거둘 수 없습니다"
    ),
}
"""heymoa 쓰기 17개의 카드 선언입니다. 도구를 더하면 여기 한 줄을 더합니다."""

_SUBJECTS = ("title", "content", "displayName", "display_name")
"""만드는 쓰기에서 새 대상의 이름인 칸입니다. 카드의 대상 줄로 올리고 줄에서는 뺍니다."""

_VALUES = {
    "OPEN": "진행 중",
    "COMPLETED": "완료",
    "CANCELLED": "취소",
    "AGENDA": "안건",
    "DECISION": "결정",
    "ACTION_ITEM": "할 일",
    "ISSUE": "이슈",
    "QUESTION": "질문",
    "STATUS_REPORT": "현황 보고",
    "INSIGHT": "인사이트",
    "NOTE_PARTICIPANTS": "참석자 전원",
    "USERS": "지정한 멤버",
}
"""카드에 사람 말로 적는 값입니다. 요청에는 원래 값이 그대로 갑니다."""

_LABELS = {
    "note_id": "회의록",
    "project_id": "프로젝트",
    "item_id": "검토 항목",
    "task_id": "할 일",
    "label": "화자 라벨",
    "segment_id": "발언",
    "notification_id": "알림",
    "title": "제목",
    "content": "내용",
    "due": "기한",
    "assignee": "담당",
    "taskStatus": "상태",
    "included": "검토본 포함",
    "userIds": "멤버",
    "guestIds": "손님",
    "displayName": "이름",
    "kind": "종류",
    "items": "항목",
    "projectId": "프로젝트",
    "taskId": "할 일",
    "itemId": "검토 항목",
    "task": "할 일",
    "changes": "바꿀 칸",
    "assignments": "지정",
    "userId": "멤버",
    "guestId": "손님",
    "participantId": "참석자",
    "audience": "받는 사람",
    "type": "종류",
    "expectedUserIds": "받는 참석자 명단",
    "subject": "제목",
    "body": "본문",
}
"""모르는 칸은 이름 그대로 적습니다. 빼지 않습니다."""

UNREADABLE = "인자를 읽지 못했습니다. 이 호출은 실행되지 않습니다."


def card_of(op: WriteOp, args: Mapping[str, Any]) -> dict[str, Any] | None:
    """승인 카드의 구조입니다. 요청의 대상(경로)과 본문을 칸마다 빠짐없이 적고, 값은 모두 이름입니다.

    이름(`NAMED`)이 없으면 승인 카드가 아니라 단계 줄이라 `None` 입니다.
    """
    if NAMED not in args:
        return None
    spec = CARDS.get(op.name) or CardSpec(op.name)
    spec = CardSpec(
        card_text(f"code/chat/card/heymoa-title/{op.name}", spec.title),
        card_text(f"code/chat/card/heymoa-warning/{op.name}", spec.warning)
        if spec.warning
        else None,
        spec.roster,
    )
    names = args.get(NAMED) or {}
    before = args.get(BEFORE)
    given = {key: value for key, value in args.items() if key not in (BEFORE, NAMED)}
    try:
        parsed = op.args.model_validate(given)
        body = op.body(parsed, before)
    except Exception:  # 모양이 틀린 인자도 카드는 섭니다. 도구는 같은 검증에서 멈춥니다.
        return {
            "title": spec.title,
            "warning": card_text("code/chat/card/unreadable", UNREADABLE),
            "fields": _rows(_named(given, names)),
        }
    values = _named(parsed.model_dump(), names)
    sent = dict(_named(body, names) or {})
    target = [_fmt(values[name]) for name in _path_fields(op.path) if name in values]
    if op.method == "POST":
        target += _subject(sent)
    card: dict[str, Any] = {"title": spec.title}
    if target:
        card["target"] = " · ".join(target)
    if spec.warning:
        card["warning"] = spec.warning
    mail = sent.pop("body", None) if "audience" in sent else None
    audience = sent.pop("audience", None)
    fields = _context(op, _named(before, names), audience)
    if spec.roster and spec.roster in sent:
        fields.append(_roster(spec.roster, sent.pop(spec.roster), _named(before, names)))
    items = sent.pop("items", None)
    if isinstance(items, list):
        card["items"] = [_item(each) for each in items]
        fields += _hoisted(card["items"])
    card["fields"] = fields + _rows(sent)
    if mail is not None:
        card["body"] = {"label": card_text("code/chat/card/body", "본문"), "text": str(mail)}
    return card


def summary_of(card: Mapping[str, Any], *, phrases: Mapping[str, str] | None = None) -> str:
    """승인 카드의 한 줄 평문입니다(제목 · 대상, 일괄 쓰기는 제목 · 건수). heymoa·Linear·GitHub 카드가 같이 씁니다."""
    if card.get("items"):
        return (
            (phrases or {})
            .get("code/chat/card/item-count", "{title} · {count}건")
            .format(title=card["title"], count=len(card["items"]))
        )
    return f"{card['title']} · {card['target']}" if card.get("target") else str(card["title"])


def title_of(op: WriteOp) -> str:
    """이름 없이 부르는 단계 줄입니다."""
    return card_text(
        f"code/chat/card/heymoa-title/{op.name}", (CARDS.get(op.name) or CardSpec(op.name)).title
    )


def _subject(sent: dict[str, Any]) -> list[str]:
    """만드는 쓰기의 새 대상 이름입니다. 한 줄에 다 들어가면 대상 줄로만 적고, 잘리면 전문은 줄에 남깁니다."""
    key = next((key for key in _SUBJECTS if isinstance(sent.get(key), str)), None)
    if key is None:
        return []
    short = short_name(str(sent[key]))
    if short == sent[key]:
        del sent[key]
    return [short]


def _roster(field: str, wanted: Any, before: Any) -> dict[str, Any]:
    """명단 교체 한 줄입니다. 바뀌기 전 명단과 견줘 든·빠진·남은 이름을 적습니다."""
    new = [_fmt(each) for each in wanted or ()]
    old_ids = before.get(field) if isinstance(before, Mapping) else None
    old = [_fmt(each) for each in old_ids or ()]
    row: dict[str, Any] = {
        "label": card_text(
            f"code/chat/card/roster/{field}", _ROSTER_LABELS.get(field, _label(field))
        )
    }
    for key, names in (
        ("added", [each for each in new if each not in old]),
        ("removed", [each for each in old if each not in new]),
        ("kept", [each for each in new if each in old]),
    ):
        if names:
            row[key] = names
    if len(row) == 1:
        row["value"] = card_text("code/chat/card/none", "없음")
    return row


def _item(item: Any) -> dict[str, Any]:
    """일괄 쓰기의 대상 하나입니다. 이름(할 일·검토 항목)이 제목, 프로젝트가 대상 줄입니다."""
    rest = dict(item) if isinstance(item, Mapping) else {"content": item}
    if isinstance(rest.get("task"), Mapping):
        rest = {**{k: v for k, v in rest.items() if k != "task"}, **rest["task"]}
    name = next((rest.pop(key) for key in ("taskId", "itemId", "content") if key in rest), None)
    shown: dict[str, Any] = {"title": _fmt(name)}
    if "projectId" in rest:
        shown["target"] = _fmt(rest.pop("projectId"))
    shown["fields"] = _rows(rest)
    return shown


def _hoisted(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """모든 대상에 같은 변경이면 그 줄을 바깥으로 올리고 항목에는 이름만 남깁니다."""
    first = items[0]["fields"] if items else []
    if len(items) < 2 or not first or any(each["fields"] != first for each in items):
        return []
    for each in items:
        each["fields"] = []
    return list(first)


def _named(value: Any, names: Mapping[str, str], field: str = "") -> Any:
    """id 칸의 값을 이름으로 바꿉니다. 본문 글은 id 꼴이어도 그대로 둡니다."""
    if isinstance(value, Mapping):
        return {key: _named(each, names, str(key)) for key, each in value.items()}
    if isinstance(value, list):
        return [_named(each, names, field) for each in value]
    if isinstance(value, str) and field in ID_FIELDS:
        # 이름을 못 읽은 대상도 서로 가를 수 있게 끝자리를 붙입니다. 대상이 빠지거나 하나로 뭉치지 않습니다.
        return (
            names.get(value) or f"{card_text('code/chat/card/unnamed', UNNAMED)} ({tail_of(value)})"
        )
    return value


def _path_fields(path: str) -> list[str]:
    return [name for _, name, _, _ in Formatter().parse(path) if name and name != "workspace_id"]


def _context(op: WriteOp, before: Any, audience: Any) -> list[dict[str, Any]]:
    """본문에 없지만 승인할 사람이 알아야 하는 것입니다. 지울 내용과 메일 받는 사람입니다."""
    if not isinstance(before, Mapping):
        return []
    if op.method == "DELETE":
        return [
            {
                "label": card_text("code/chat/card/deleted-content", "지울 내용"),
                "value": _fmt(before.get("content")),
            }
        ]
    recipients = before.get(RECIPIENTS)
    if isinstance(recipients, Sequence) and not isinstance(recipients, str):
        kind = audience.get("type") if isinstance(audience, Mapping) else None
        label = (
            f"{card_text('code/chat/card/recipients', '받는 사람')}({_fmt(kind)})"
            if kind
            else card_text("code/chat/card/recipients", "받는 사람")
        )
        return [{"label": label, "value": ", ".join(_fmt(each) for each in recipients)}]
    return []


def _rows(value: Any, label: str = "") -> list[dict[str, Any]]:
    """본문을 카드 줄로 폅니다. 바뀌는 칸은 전·후 한 줄입니다."""
    if isinstance(value, Mapping):
        if set(value) == {"before", "value"}:
            return [
                {"label": label, "before": _fmt(value["before"]), "after": _fmt(value["value"])}
            ]
        if _is_person(value):
            return [{"label": label, "value": _person(value)}]
        return [row for key, each in value.items() for row in _rows(each, _label(key))]
    if isinstance(value, list) and any(isinstance(each, Mapping) for each in value):
        return [row for each in value for row in _speaker_rows(each, label)]
    return [{"label": label, "value": _fmt(value)}]


def _speaker_rows(item: Any, label: str) -> list[dict[str, Any]]:
    """목록 칸의 한 항목입니다. 화자 지정은 「화자 A: 김멤버」 한 줄입니다."""
    if isinstance(item, Mapping) and isinstance(item.get("label"), str):
        rest = {key: each for key, each in item.items() if key != "label"}
        return [
            {
                "label": card_text("code/chat/card/speaker", "화자 {label}").format(
                    label=item["label"]
                ),
                "value": _fmt(list(rest.values()) or None),
            }
        ]
    return _rows(item, label)


def _label(key: Any) -> str:
    return card_text(f"code/chat/card/heymoa-label/{key}", _LABELS.get(str(key), str(key)))


def _is_person(value: Mapping[str, Any]) -> bool:
    return "type" in value and ("id" in value or "label" in value)


def _fmt(value: Any) -> str:
    if value is None:
        return card_text("code/chat/card/none", "없음")
    if isinstance(value, bool):
        return (
            card_text("code/chat/card/yes", "예")
            if value
            else card_text("code/chat/card/no", "아니오")
        )
    if isinstance(value, Mapping) and _is_person(value):
        return _person(value)
    if isinstance(value, Mapping):
        return ", ".join(f"{_label(key)} {_fmt(each)}" for key, each in value.items())
    if isinstance(value, list):
        return ", ".join(_fmt(each) for each in value) or card_text("code/chat/card/none", "없음")
    return card_text(f"code/chat/card/heymoa-value/{value}", _VALUES.get(str(value), str(value)))


def _person(assignee: Mapping[str, Any]) -> str:
    """담당 한 사람입니다. 사람이면 이름, 회의 화자면 「화자 B」입니다."""
    if assignee.get("label"):
        note = assignee.get("noteId")
        return card_text("code/chat/card/speaker", "화자 {label}").format(
            label=assignee["label"]
        ) + (f" ({note})" if note else "")
    return _fmt(assignee.get("id"))
