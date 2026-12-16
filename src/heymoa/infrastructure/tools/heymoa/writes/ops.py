"""heymoa 쓰기 도구 17개의 선언입니다. 이름은 server `AgentWriteOperation.toolName` 그대로이고, 도구는 `WriteOp` 한 줄에서 만듭니다."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from heymoa.infrastructure.tools.heymoa import args as a
from heymoa.infrastructure.tools.heymoa.writes import bodies as b

__all__ = ["WRITES", "WriteOp"]

type Body = Callable[[Any, Any], Mapping[str, Any] | None]
"""(검증된 인자, 바뀌기 전 값) → 요청 본문입니다."""


@dataclass(frozen=True, slots=True)
class WriteOp:
    name: str
    bundle: str
    method: str
    path: str
    """`{workspace_id}` 는 턴에서, 나머지 자리는 같은 이름의 인자에서 채웁니다."""
    args: type[a.WriteArgs]
    body: Body
    description: str
    done: str
    """성공했을 때 결과 첫 줄입니다."""


NOTES = "heymoa.notes"
PARTICIPANTS = "heymoa.participants"
REVIEW = "heymoa.review"
TASKS = "heymoa.tasks"
SPEAKERS = "heymoa.speakers"
MAIL = "heymoa.mail"
NOTIFICATIONS = "heymoa.notifications"

_NOTE = "/internal/v1/notes/{note_id}"
_TASKS = "/internal/v1/workspaces/{workspace_id}"


def _op(
    name: str,
    bundle: str,
    method: str,
    path: str,
    args: type[a.WriteArgs],
    body: Body,
    description: str,
    done: str,
) -> WriteOp:
    return WriteOp(name, bundle, method, path, args, body, description, done)


WRITES: tuple[WriteOp, ...] = (
    _op(
        "heymoa_create_note",
        NOTES,
        "POST",
        "/internal/v1/projects/{project_id}/notes",
        a.NoteCreateArgs,
        b.build_note_create,
        "프로젝트에 새 회의록을 만듭니다. 실행 전에 사용자 승인을 받습니다.",
        "회의록을 만들었습니다.",
    ),
    _op(
        "heymoa_update_note",
        NOTES,
        "PATCH",
        _NOTE,
        a.NoteTitleArgs,
        b.build_note_title,
        "회의록 제목을 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "회의록 제목을 바꿨습니다.",
    ),
    _op(
        "heymoa_replace_note_participants",
        PARTICIPANTS,
        "PUT",
        _NOTE + "/participants",
        a.ParticipantsArgs,
        b.build_participants,
        "회의 참석 멤버를 주어진 목록으로 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "참석 멤버를 바꿨습니다.",
    ),
    _op(
        "heymoa_create_note_guest_participant",
        PARTICIPANTS,
        "POST",
        _NOTE + "/participants/guests",
        a.GuestCreateArgs,
        b.build_guest_create,
        "계정 없는 손님 참석자를 회의에 더합니다. 실행 전에 사용자 승인을 받습니다.",
        "손님 참석자를 더했습니다.",
    ),
    _op(
        "heymoa_replace_note_guest_participants",
        PARTICIPANTS,
        "PUT",
        _NOTE + "/participants/guests",
        a.GuestsArgs,
        b.build_guests,
        "회의 손님 참석자를 주어진 목록으로 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "손님 참석자를 바꿨습니다.",
    ),
    _op(
        "heymoa_create_review_item",
        REVIEW,
        "POST",
        _NOTE + "/meeting-review/items",
        a.ReviewItemCreateArgs,
        b.build_review_item_create,
        "회의 검토본에 항목을 더합니다. 실행 전에 사용자 승인을 받습니다.",
        "검토 항목을 더했습니다.",
    ),
    _op(
        "heymoa_update_review_item",
        REVIEW,
        "PATCH",
        _NOTE + "/meeting-review/items/{item_id}",
        a.ReviewItemArgs,
        b.build_review_item,
        "회의 검토 항목 하나의 내용·기한·담당·포함 여부를 바꿉니다. 바꿀 칸만 채웁니다. "
        "실행 전에 사용자 승인을 받습니다.",
        "검토 항목을 바꿨습니다.",
    ),
    _op(
        "heymoa_batch_update_review_items",
        REVIEW,
        "PATCH",
        _NOTE + "/meeting-review/items/batch",
        a.ReviewItemsArgs,
        b.build_review_items,
        "한 회의의 검토 항목 여럿을 한 번에 바꿉니다. 승인 카드는 한 장입니다.",
        "검토 항목을 한 번에 바꿨습니다.",
    ),
    _op(
        "heymoa_create_task",
        TASKS,
        "POST",
        _TASKS + "/projects/{project_id}/tasks",
        a.TaskCreateArgs,
        b.build_task_create,
        "프로젝트에 할 일을 만듭니다. 실행 전에 사용자 승인을 받습니다.",
        "할 일을 만들었습니다.",
    ),
    _op(
        "heymoa_update_task",
        TASKS,
        "PUT",
        _TASKS + "/projects/{project_id}/tasks/{task_id}",
        a.TaskArgs,
        b.build_task,
        "할 일 하나의 내용·기한·담당·상태를 바꿉니다. 바꿀 칸만 채웁니다. 실행 전에 사용자 승인을 받습니다.",
        "할 일을 바꿨습니다.",
    ),
    _op(
        "heymoa_batch_create_tasks",
        TASKS,
        "POST",
        _TASKS + "/tasks/batch",
        a.TasksCreateArgs,
        b.build_tasks_create,
        "할 일 여럿을 한 번에 만듭니다. 승인 카드는 한 장입니다.",
        "할 일을 한 번에 만들었습니다.",
    ),
    _op(
        "heymoa_batch_update_tasks",
        TASKS,
        "PATCH",
        _TASKS + "/tasks/batch",
        a.TasksArgs,
        b.build_tasks,
        "할 일 여럿을 한 번에 바꿉니다. 승인 카드는 한 장입니다.",
        "할 일을 한 번에 바꿨습니다.",
    ),
    _op(
        "heymoa_assign_speakers",
        SPEAKERS,
        "PUT",
        _NOTE + "/speakers",
        a.SpeakersArgs,
        b.build_speakers,
        "회의 화자 라벨 여럿을 사람에게 한 번에 지정합니다. 실행 전에 사용자 승인을 받습니다.",
        "화자를 지정했습니다.",
    ),
    _op(
        "heymoa_assign_speaker_label",
        SPEAKERS,
        "PUT",
        _NOTE + "/speakers/{label}",
        a.SpeakerArgs,
        b.build_speaker,
        "회의 화자 라벨 하나를 사람에게 지정합니다. 실행 전에 사용자 승인을 받습니다.",
        "화자를 지정했습니다.",
    ),
    _op(
        "heymoa_assign_segment_speaker",
        SPEAKERS,
        "PUT",
        _NOTE + "/segments/{segment_id}/speaker",
        a.SegmentSpeakerArgs,
        b.build_speaker,
        "전사 발언 하나의 화자를 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "발언의 화자를 바꿨습니다.",
    ),
    _op(
        "heymoa_mark_notification_read",
        NOTIFICATIONS,
        "PUT",
        "/internal/v1/notifications/{notification_id}/read",
        a.NotificationArgs,
        b.no_body,
        "알림 하나를 읽음으로 둡니다. 실행 전에 사용자 승인을 받습니다.",
        "알림을 읽음으로 뒀습니다.",
    ),
    _op(
        "heymoa_send_note_result_mail",
        MAIL,
        "POST",
        _NOTE + "/result-mails",
        a.MailArgs,
        b.build_mail,
        "회의 결과 메일을 보냅니다. 본문은 그대로 나가며 보낸 메일은 거둘 수 없습니다. "
        "실행 전에 사용자 승인을 받습니다.",
        "회의 결과 메일을 접수했습니다.",
    ),
)
"""heymoa 쓰기 도구 17개의 선언입니다."""
