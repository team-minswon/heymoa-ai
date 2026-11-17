"""heymoa 쓰기 도구가 server 로 보내는 요청 본문을 만듭니다. 함수마다 (검증된 인자, 바뀌기 전 값)을 받습니다."""

from collections.abc import Mapping, Sequence
from typing import Any

from heymoa.infrastructure.tools.heymoa import args as a

__all__ = [
    "MissingBeforeError",
    "NothingToChangeError",
    "build_guest_create",
    "build_guests",
    "build_mail",
    "build_note_create",
    "build_note_title",
    "build_participants",
    "build_review_item",
    "build_review_item_create",
    "build_review_items",
    "build_speaker",
    "build_speakers",
    "build_task",
    "build_task_create",
    "build_tasks",
    "build_tasks_create",
    "no_body",
]


class MissingBeforeError(Exception):
    """바뀌기 전 값이 state 에 없어 쓰기를 멈출 때 냅니다."""


class NothingToChangeError(Exception):
    pass


def build_note_create(args: a.NoteCreateArgs, _before: Any) -> dict[str, Any]:
    return {"title": args.title}


def build_note_title(args: a.NoteTitleArgs, before: Any) -> dict[str, Any]:
    return {"title": {"before": _one_before(before, "title"), "value": args.title}}


def build_participants(args: a.ParticipantsArgs, _before: Any) -> dict[str, Any]:
    return {"userIds": args.user_ids}


def build_guest_create(args: a.GuestCreateArgs, _before: Any) -> dict[str, Any]:
    return {"displayName": args.display_name}


def build_guests(args: a.GuestsArgs, _before: Any) -> dict[str, Any]:
    return {"guestIds": args.guest_ids}


def build_review_item_create(args: a.ReviewItemCreateArgs, _before: Any) -> dict[str, Any]:
    return _dropping_none(
        kind=args.kind,
        content=args.content,
        due=args.due,
        assignee=_assignee(args.assignee, with_note=False),
    )


def build_review_item(args: a.ReviewItemArgs, before: Any) -> dict[str, Any]:
    return _changes(args, before, task=False)


def build_review_items(args: a.ReviewItemsArgs, befores: Any) -> dict[str, Any]:
    each = _each_before(befores, len(args.items))
    return {
        "items": [
            {"itemId": item.item_id, "changes": _changes(item, before, task=False)}
            for item, before in zip(args.items, each, strict=True)
        ]
    }


def build_task_create(args: a.TaskCreateArgs, _before: Any) -> dict[str, Any]:
    return _new_task(args)


def build_task(args: a.TaskArgs, before: Any) -> dict[str, Any]:
    return _changes(args, before, task=True)


def build_tasks_create(args: a.TasksCreateArgs, _before: Any) -> dict[str, Any]:
    return {"items": [{"projectId": i.project_id, "task": _new_task(i)} for i in args.items]}


def build_tasks(args: a.TasksArgs, befores: Any) -> dict[str, Any]:
    each = _each_before(befores, len(args.items))
    return {
        "items": [
            {
                "projectId": item.project_id,
                "taskId": item.task_id,
                "changes": _changes(item, before, task=True),
            }
            for item, before in zip(args.items, each, strict=True)
        ]
    }


def build_speakers(args: a.SpeakersArgs, _before: Any) -> dict[str, Any]:
    return {"assignments": [{"label": i.label, **_speaker(i)} for i in args.assignments]}


def build_speaker(args: a.SpeakerTarget, _before: Any) -> dict[str, Any]:
    return _speaker(args)


def build_mail(args: a.MailArgs, before: Any) -> dict[str, Any]:
    """메일 요청 본문을 만듭니다. 참석 멤버 전원에게 보낼 때는 카드에 보인 명단을 `expectedUserIds` 로 같이 보냅니다."""
    recipients = _one_before(before, "userIds")
    audience: dict[str, Any] = {"type": args.audience}
    if args.audience == "USERS":
        audience["userIds"] = args.user_ids
    else:
        audience["expectedUserIds"] = recipients
    return {"audience": audience, "subject": args.subject, "body": args.body}


def no_body(_args: Any, _before: Any) -> None:
    return None


def _assignee(
    value: a.Assignee | a.PersonAssignee | None, *, with_note: bool
) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, a.PersonAssignee):
        return {"type": value.type, "id": value.id}
    wire = {"type": value.type, "id": value.id, "label": value.label}
    if with_note:
        wire["noteId"] = value.note_id
    return {key: each for key, each in wire.items() if each is not None}


def _changes(
    changes: a.TaskChanges | a.ReviewItemChanges, before: Any, *, task: bool
) -> dict[str, Any]:
    """바꿀 칸마다 `{before, value}` 를 만듭니다. `before` 는 카드를 내기 전에 읽은 값입니다."""
    wanted: dict[str, Any] = {}
    if changes.content is not None:
        wanted["content"] = changes.content
    if changes.due is not None or changes.clear_due:
        wanted["due"] = None if changes.clear_due else changes.due
    if changes.assignee is not None or changes.clear_assignee:
        wanted["assignee"] = (
            None if changes.clear_assignee else _assignee(changes.assignee, with_note=task)
        )
    if isinstance(changes, a.TaskChanges) and changes.task_status is not None:
        wanted["taskStatus"] = changes.task_status
    if isinstance(changes, a.ReviewItemChanges) and changes.included is not None:
        wanted["included"] = changes.included
    if not wanted:
        raise NothingToChangeError
    if not isinstance(before, Mapping):
        raise MissingBeforeError
    return {field: {"before": before.get(field), "value": value} for field, value in wanted.items()}


def _each_before(befores: Any, count: int) -> list[Any]:
    if not isinstance(befores, Sequence) or len(befores) != count:
        raise MissingBeforeError
    return list(befores)


def _one_before(before: Any, field: str) -> Any:
    if not isinstance(before, Mapping) or field not in before:
        raise MissingBeforeError
    return before[field]


def _dropping_none(**fields: Any) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not None}


def _speaker(target: a.SpeakerTarget) -> dict[str, Any]:
    return _dropping_none(
        userId=target.user_id, guestId=target.guest_id, participantId=target.participant_id
    )


def _new_task(item: a.TaskCreateArgs | a.TaskCreateItem) -> dict[str, Any]:
    return _dropping_none(
        content=item.content, due=item.due, assignee=_assignee(item.assignee, with_note=False)
    )
