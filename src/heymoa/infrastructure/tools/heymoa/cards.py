"""heymoa 쓰기의 승인 카드입니다. **카드는 실제로 보낼 요청에서 만듭니다.**

모델 인자를 따로 읽어 카드를 쓰면 카드와 요청이 갈라집니다(빠진 칸, 잘린 글, 기본값). 그래서 도구가 실행 때
쓰는 것과 같은 인자 검증·본문 조립(`WriteOp.body`)을 거친 요청 본문을 칸마다 빠짐없이 그대로 적습니다.
글을 자르지 않고, 일괄 쓰기는 항목마다, 메일은 받는 사람과 본문 전문을 적습니다.

id 칸(`names.ID_FIELDS`)의 값은 카드 전에 읽은 이름으로 적습니다. 사람은 id 로 대상을 알아보지 못합니다.
이름을 못 읽은 id 는 일반 명사로 적고, id 는 모델 쪽 결과에만 남깁니다.
"""

from collections.abc import Mapping, Sequence
from string import Formatter
from typing import Any

from heymoa.infrastructure.tools.heymoa.names import ID_FIELDS, UNNAMED, tail_of
from heymoa.infrastructure.tools.heymoa.writes import WriteOp

__all__ = ["BEFORE", "NAMED", "card_of"]

BEFORE = "_before"
"""승인 노드가 카드에만 얹는 칸입니다. 카드 전에 읽은 값이고, 도구는 같은 값을 state 에서 읽습니다."""

NAMED = "_names"
"""승인 노드가 카드에만 얹는 칸입니다. 카드 전에 읽은 id → 이름입니다. 없으면 단계 줄이라 머리줄만 씁니다."""

RECIPIENTS = "recipients"
"""메일 받는 사람의 이름입니다. 카드 전에 읽어 카드에 적고, 명단은 요청의 `expectedUserIds` 로도 갑니다."""

_HEADS = {
    "heymoa_create_note": "회의록 만들기",
    "heymoa_update_note": "회의록 제목 바꾸기",
    "heymoa_create_agenda": "안건 더하기",
    "heymoa_update_agenda": "안건 바꾸기",
    "heymoa_delete_agenda": "안건 지우기",
    "heymoa_replace_note_participants": "참석 멤버 바꾸기(목록에 없는 멤버는 빠집니다)",
    "heymoa_create_note_guest_participant": "손님 참석자 더하기",
    "heymoa_replace_note_guest_participants": "손님 참석자 바꾸기(목록에 없는 손님은 빠집니다)",
    "heymoa_create_review_item": "검토 항목 더하기",
    "heymoa_update_review_item": "검토 항목 바꾸기",
    "heymoa_batch_update_review_items": "검토 항목 한 번에 바꾸기",
    "heymoa_create_task": "할 일 만들기",
    "heymoa_update_task": "할 일 바꾸기",
    "heymoa_batch_create_tasks": "할 일 한 번에 만들기",
    "heymoa_batch_update_tasks": "할 일 한 번에 바꾸기",
    "heymoa_assign_speakers": "화자 지정",
    "heymoa_assign_speaker_label": "화자 지정",
    "heymoa_assign_segment_speaker": "발언 화자 바꾸기",
    "heymoa_mark_notification_read": "알림을 읽음으로 표시",
    "heymoa_send_note_result_mail": "회의 결과 메일 보내기(보낸 메일은 거둘 수 없습니다)",
}

_LABELS = {
    "note_id": "회의록",
    "project_id": "프로젝트",
    "agenda_id": "안건",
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


def card_of(op: WriteOp, args: Mapping[str, Any]) -> str:
    """승인 카드 전문입니다. 요청의 대상(경로)과 본문을 칸마다 빠짐없이 적습니다.

    이름(`NAMED`)이 없으면 승인 카드가 아니라 단계 줄이라 머리줄만 씁니다. 전문은 승인 카드가 보입니다.
    """
    head = _HEADS.get(op.name, op.name)
    if NAMED not in args:
        return head
    names = args.get(NAMED) or {}
    before = args.get(BEFORE)
    given = {key: value for key, value in args.items() if key not in (BEFORE, NAMED)}
    try:
        parsed = op.args.model_validate(given)
        body = op.body(parsed, before)
    except Exception:  # 모양이 틀린 인자도 카드는 섭니다. 도구는 같은 검증에서 멈춥니다.
        return f"{head}\n{UNREADABLE}\n{_fmt(_named(given, names))}"
    values = _named(parsed.model_dump(), names)
    lines = [head]
    lines += [
        f"{_LABELS.get(name, name)}: {_fmt(values[name])}"
        for name in _path_fields(op.path)
        if name in values
    ]
    lines += _context(op, _named(before, names))
    lines += _lines(_named(body, names))
    return "\n".join(lines)


def _named(value: Any, names: Mapping[str, str], field: str = "") -> Any:
    """id 칸의 값을 이름으로 바꿉니다. 본문 글은 id 꼴이어도 그대로 둡니다."""
    if isinstance(value, Mapping):
        return {key: _named(each, names, str(key)) for key, each in value.items()}
    if isinstance(value, list):
        return [_named(each, names, field) for each in value]
    if isinstance(value, str) and field in ID_FIELDS:
        # 이름을 못 읽은 대상도 서로 가를 수 있게 끝자리를 붙입니다. 대상이 빠지거나 하나로 뭉치지 않습니다.
        return names.get(value) or f"{UNNAMED} ({tail_of(value)})"
    return value


def _path_fields(path: str) -> list[str]:
    return [name for _, name, _, _ in Formatter().parse(path) if name and name != "workspace_id"]


def _context(op: WriteOp, before: Any) -> list[str]:
    """본문에 없지만 승인할 사람이 알아야 하는 것입니다. 무엇을 고치는지(지금 내용), 지울 내용, 메일 받는 사람입니다."""
    if isinstance(before, list):
        names = [_name(each) for each in before]
        return [f"대상 {len(names)}건: " + " / ".join(f"{i}. {n}" for i, n in enumerate(names, 1))]
    if not isinstance(before, Mapping):
        return []
    if op.method == "DELETE":
        return [f"지울 내용: {_fmt(before.get('content'))}"]
    recipients = before.get(RECIPIENTS)
    if isinstance(recipients, Sequence) and not isinstance(recipients, str):
        return [f"받는 사람 {len(recipients)}명: {', '.join(_fmt(each) for each in recipients)}"]
    return [f"대상: {_name(before)}"]


def _name(before: Any) -> str:
    known = before if isinstance(before, Mapping) else {}
    return _fmt(known.get("content") or known.get("title"))


def _lines(value: Any, label: str = "", depth: int = 0) -> list[str]:
    pad = "  " * depth
    if isinstance(value, Mapping):
        if set(value) == {"before", "value"}:
            return [f"{pad}{label}: {_fmt(value['before'])} → {_fmt(value['value'])}"]
        nested = depth + 1 if label else depth
        out = [f"{pad}{label}:"] if label else []
        for key, each in value.items():
            out += _lines(each, _LABELS.get(str(key), str(key)), nested)
        return out
    if isinstance(value, list):
        if all(not isinstance(each, Mapping | list) for each in value):
            return [f"{pad}{label}: {', '.join(_fmt(each) for each in value) or '없음'}"]
        out = [f"{pad}{label}: {len(value)}건"]
        for index, each in enumerate(value, start=1):
            out += _lines(each, f"{index}", depth + 1)
        return out
    return [f"{pad}{label}: {_fmt(value)}"]


def _fmt(value: Any) -> str:
    if value is None:
        return "없음"
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, Mapping) and "type" in value and ("id" in value or "label" in value):
        return _person(value)
    if isinstance(value, Mapping):
        return ", ".join(
            f"{_LABELS.get(str(key), key)} {_fmt(each)}" for key, each in value.items()
        )
    if isinstance(value, list):
        return ", ".join(_fmt(each) for each in value) or "없음"
    return str(value)


def _person(assignee: Mapping[str, Any]) -> str:
    """담당 한 사람입니다. 사람이면 이름, 회의 화자면 「화자 B」입니다."""
    if assignee.get("label"):
        note = assignee.get("noteId")
        return f"화자 {assignee['label']}" + (f"({note})" if note else "")
    return _fmt(assignee.get("id"))
