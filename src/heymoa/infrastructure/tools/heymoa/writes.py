"""heymoa 쓰기 도구 17개입니다. 이름은 server `AgentWriteOperation.toolName` 그대로입니다.

승인 행의 `tool` 이 그 이름과 같아야 server 쓰기 가드를 지나므로 계약 이름에 점을 쓰지 않습니다. 도구는 표 한 줄
(`WriteOp`)에서 만듭니다. 경로·방법·본문만 다르고 승인 id·요청자·결과 읽기는 같습니다.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from string import Formatter
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure, WriteOutcome
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa import args as a
from heymoa.infrastructure.tools.heymoa.calls import (
    ARGS_DIGEST,
    CARD_DIGEST,
    approval_id_of,
    args_digest,
    befores_of,
    names_of,
)
from heymoa.infrastructure.tools.heymoa.names import ID_FIELDS, NAME_CHARS
from heymoa.infrastructure.tools.result import ToolResult, failed_with
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["FAILURES", "WRITES", "WriteOp", "build_write"]

type Body = Callable[[Any, Any], Mapping[str, Any] | None]
"""(검증된 인자, 바뀌기 전 값) → 요청 본문입니다."""


class MissingBeforeError(Exception):
    """바뀌기 전 값이 state 에 없습니다. 카드에 보인 값과 다른 값을 보내지 않으려고 쓰기를 멈춥니다."""


class NothingToChangeError(Exception):
    pass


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


NO_SERVER = "heymoa 쓰기를 이 환경에서 쓸 수 없습니다. 무엇을 바꿀지까지만 안내합니다."
NO_APPROVAL = (
    "이 쓰기의 승인 기록을 찾지 못해 보내지 않았습니다. 다시 부르면 새 승인 카드가 섭니다."
)
NO_BEFORE = "바뀌기 전 값을 server 에서 읽지 못해 보내지 않았습니다. 대상 id 가 맞는지 확인하고 다시 부릅니다."
NOTHING = "바꿀 칸이 없습니다. 바꿀 값을 채워 다시 부릅니다."
CHANGED = (
    "승인 카드에 보인 인자와 지금 인자가 달라 보내지 않았습니다. 다시 부르면 새 승인 카드가 섭니다."
)

FAILURES: Mapping[AgentApiFailure, str] = {
    AgentApiFailure.UNAVAILABLE: "heymoa server 가 답하지 않아 반영됐는지 알 수 없습니다. 사용자에게 화면에서 확인해 달라고 알립니다.",
    AgentApiFailure.SCOPE_DENIED: "이 대화의 워크스페이스나 범위 밖이라 바꿀 수 없습니다. 사용자에게 그 이유를 알립니다.",
    AgentApiFailure.APPROVAL_INVALID: "승인과 요청이 맞지 않아 server 가 거절했습니다. 같은 쓰기를 다시 부르면 새 승인 카드가 섭니다.",
    AgentApiFailure.MAIL_LIMIT: "오늘은 회의 결과 메일을 더 보낼 수 없습니다. 사용자에게 내일 다시 보내야 한다고 알립니다.",
    AgentApiFailure.NOT_FOUND: "대상을 찾지 못했습니다. 지워졌거나 id 가 틀렸습니다. 읽기 도구로 다시 확인합니다.",
    AgentApiFailure.TURN_GONE: "이 대화 턴이 끝나 더 진행할 수 없습니다. 다시 부르지 말고, 사용자에게 새로 요청해 달라고 알립니다.",
    AgentApiFailure.INVALID_REQUEST: "server 가 요청 값을 거절했습니다. 자료의 이유를 보고 값을 고치거나, 고칠 수 없으면 사용자에게 알립니다.",
    AgentApiFailure.REFUSED: "지금 상태에서는 바꿀 수 없다고 server 가 거절했습니다(확정된 검토, 끝나지 않은 회의 같은 것). 이유를 사용자에게 알립니다.",
    AgentApiFailure.INVALID_RESPONSE: "server 응답을 읽지 못해 반영됐는지 알 수 없습니다. 사용자에게 화면에서 확인해 달라고 알립니다.",
}
"""모델에게 가는 문장입니다. server 가 준 코드와 문구는 자료(`detail`)로 따로 실립니다."""

OVERWRITTEN = (
    "승인 뒤 누군가 바꾼 값을 덮어썼습니다: {fields}. 답에서 사용자에게 이 사실을 알립니다."
)


type CardDigest = Callable[[Mapping[str, Any], Any, Mapping[str, str]], str]
"""(인자, 바뀌기 전 값, 이름 표) → 승인 카드의 지문입니다."""


def build_write(op: WriteOp, deps: ToolDeps, card_digest: CardDigest) -> BaseTool:
    async def run(runtime: ToolRuntime[AgentContext], **given: Any) -> tuple[str, ToolResult]:
        metrics = runtime.context.metrics
        if deps.heymoa is None:
            metrics.record_write(op.name, "no_server")
            return failed_with(NO_SERVER)
        approval_id = approval_id_of(runtime)
        if not approval_id:
            metrics.record_write(op.name, "no_approval")
            return failed_with(NO_APPROVAL)
        parsed = op.args.model_validate(given)
        ids = parsed.model_dump(exclude={"runtime"})
        names = names_of(runtime)
        if names.get(ARGS_DIGEST) != args_digest(ids):
            metrics.record_write(op.name, "changed")
            return failed_with(CHANGED)
        try:
            body = op.body(parsed, befores_of(runtime))
        except MissingBeforeError:
            metrics.record_write(op.name, "no_before")
            return failed_with(NO_BEFORE)
        except NothingToChangeError:
            metrics.record_write(op.name, "nothing")
            return failed_with(NOTHING)
        # 사람이 승인한 근거는 카드라 같은 요청·바뀌기 전 값·이름으로 다시 만든 카드가 같아야 보냅니다.
        if names.get(CARD_DIGEST) != card_digest(given, befores_of(runtime), names):
            metrics.record_write(op.name, "changed")
            return failed_with(CHANGED)
        turn = runtime.context.turn
        try:
            outcome = await deps.heymoa.write(op.method, op.path, turn, ids, approval_id, body)
        except AgentApiError as error:
            metrics.record_write(op.name, error.failure.value)
            return failed_with(FAILURES[error.failure], detail=error.detail)
        metrics.record_write(op.name, "ok")
        shown = _shown(op, outcome, _subject(op, ids, names), phrases=deps.phrases)
        return ToolResult(text=_render(op, outcome), outcome=shown).as_tool_return()

    return StructuredTool.from_function(
        coroutine=run,
        name=op.name,
        description=op.description,
        args_schema=op.args,
        response_format="content_and_artifact",
    )


def _render(op: WriteOp, outcome: WriteOutcome) -> str:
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


def _shown(
    op: WriteOp, outcome: WriteOutcome, subject: str, *, phrases: Mapping[str, str] | None = None
) -> str:
    """단계 카드에 서는 사용자용 결과 한 줄입니다. id 없이 대상 이름으로 말하고, 모델에게 하는 안내는 싣지 않습니다."""
    # `done` 은 모두 「…었/았/했습니다.」 꼴이라 끝만 바꿔 해요체로 씁니다.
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


def _subject(op: WriteOp, ids: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """결과 한 줄의 대상 이름입니다. 만드는 쓰기는 새 내용, 고치는 쓰기는 경로 대상의 이름입니다."""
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
    """일괄 쓰기의 항목별 결과입니다. 일부가 거절돼도 나머지는 반영됐습니다."""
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


# 본문 조립 ------------------------------------------------------------------------------------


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
    """바꿀 칸마다 `{before, value}` 입니다. `before` 는 카드를 내기 전에 읽은 값입니다."""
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


def _mail(args: a.MailArgs, before: Any) -> dict[str, Any]:
    """회의 참석 멤버 전원에게 보낼 때는 카드에 보인 명단을 `expectedUserIds` 로 같이 보냅니다.
    그사이 참석자가 바뀌면 server 가 거절해, 카드에 없던 사람에게 메일이 가지 않습니다."""
    recipients = _one_before(before, "userIds")
    audience: dict[str, Any] = {"type": args.audience}
    if args.audience == "USERS":
        audience["userIds"] = args.user_ids
    else:
        audience["expectedUserIds"] = recipients
    return {"audience": audience, "subject": args.subject, "body": args.body}


def _review_items(args: a.ReviewItemsArgs, befores: Any) -> dict[str, Any]:
    each = _each_before(befores, len(args.items))
    return {
        "items": [
            {"itemId": item.item_id, "changes": _changes(item, before, task=False)}
            for item, before in zip(args.items, each, strict=True)
        ]
    }


def _tasks(args: a.TasksArgs, befores: Any) -> dict[str, Any]:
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


# 표 -------------------------------------------------------------------------------------------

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


def _no_body(_args: Any, _before: Any) -> None:
    return None


WRITES: tuple[WriteOp, ...] = (
    _op(
        "heymoa_create_note",
        NOTES,
        "POST",
        "/internal/v1/projects/{project_id}/notes",
        a.NoteCreateArgs,
        lambda x, _: {"title": x.title},
        "프로젝트에 새 회의록을 만듭니다. 실행 전에 사용자 승인을 받습니다.",
        "회의록을 만들었습니다.",
    ),
    _op(
        "heymoa_update_note",
        NOTES,
        "PATCH",
        _NOTE,
        a.NoteTitleArgs,
        lambda x, b: {"title": {"before": _one_before(b, "title"), "value": x.title}},
        "회의록 제목을 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "회의록 제목을 바꿨습니다.",
    ),
    _op(
        "heymoa_replace_note_participants",
        PARTICIPANTS,
        "PUT",
        _NOTE + "/participants",
        a.ParticipantsArgs,
        lambda x, _: {"userIds": x.user_ids},
        "회의 참석 멤버를 주어진 목록으로 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "참석 멤버를 바꿨습니다.",
    ),
    _op(
        "heymoa_create_note_guest_participant",
        PARTICIPANTS,
        "POST",
        _NOTE + "/participants/guests",
        a.GuestCreateArgs,
        lambda x, _: {"displayName": x.display_name},
        "계정 없는 손님 참석자를 회의에 더합니다. 실행 전에 사용자 승인을 받습니다.",
        "손님 참석자를 더했습니다.",
    ),
    _op(
        "heymoa_replace_note_guest_participants",
        PARTICIPANTS,
        "PUT",
        _NOTE + "/participants/guests",
        a.GuestsArgs,
        lambda x, _: {"guestIds": x.guest_ids},
        "회의 손님 참석자를 주어진 목록으로 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "손님 참석자를 바꿨습니다.",
    ),
    _op(
        "heymoa_create_review_item",
        REVIEW,
        "POST",
        _NOTE + "/meeting-review/items",
        a.ReviewItemCreateArgs,
        lambda x, _: _dropping_none(
            kind=x.kind,
            content=x.content,
            due=x.due,
            assignee=_assignee(x.assignee, with_note=False),
        ),
        "회의 검토본에 항목을 더합니다. 실행 전에 사용자 승인을 받습니다.",
        "검토 항목을 더했습니다.",
    ),
    _op(
        "heymoa_update_review_item",
        REVIEW,
        "PATCH",
        _NOTE + "/meeting-review/items/{item_id}",
        a.ReviewItemArgs,
        lambda x, b: _changes(x, b, task=False),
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
        _review_items,
        "한 회의의 검토 항목 여럿을 한 번에 바꿉니다. 승인 카드는 한 장입니다.",
        "검토 항목을 한 번에 바꿨습니다.",
    ),
    _op(
        "heymoa_create_task",
        TASKS,
        "POST",
        _TASKS + "/projects/{project_id}/tasks",
        a.TaskCreateArgs,
        lambda x, _: _new_task(x),
        "프로젝트에 할 일을 만듭니다. 실행 전에 사용자 승인을 받습니다.",
        "할 일을 만들었습니다.",
    ),
    _op(
        "heymoa_update_task",
        TASKS,
        "PUT",
        _TASKS + "/projects/{project_id}/tasks/{task_id}",
        a.TaskArgs,
        lambda x, b: _changes(x, b, task=True),
        "할 일 하나의 내용·기한·담당·상태를 바꿉니다. 바꿀 칸만 채웁니다. 실행 전에 사용자 승인을 받습니다.",
        "할 일을 바꿨습니다.",
    ),
    _op(
        "heymoa_batch_create_tasks",
        TASKS,
        "POST",
        _TASKS + "/tasks/batch",
        a.TasksCreateArgs,
        lambda x, _: {
            "items": [{"projectId": i.project_id, "task": _new_task(i)} for i in x.items]
        },
        "할 일 여럿을 한 번에 만듭니다. 승인 카드는 한 장입니다.",
        "할 일을 한 번에 만들었습니다.",
    ),
    _op(
        "heymoa_batch_update_tasks",
        TASKS,
        "PATCH",
        _TASKS + "/tasks/batch",
        a.TasksArgs,
        _tasks,
        "할 일 여럿을 한 번에 바꿉니다. 승인 카드는 한 장입니다.",
        "할 일을 한 번에 바꿨습니다.",
    ),
    _op(
        "heymoa_assign_speakers",
        SPEAKERS,
        "PUT",
        _NOTE + "/speakers",
        a.SpeakersArgs,
        lambda x, _: {"assignments": [{"label": i.label, **_speaker(i)} for i in x.assignments]},
        "회의 화자 라벨 여럿을 사람에게 한 번에 지정합니다. 실행 전에 사용자 승인을 받습니다.",
        "화자를 지정했습니다.",
    ),
    _op(
        "heymoa_assign_speaker_label",
        SPEAKERS,
        "PUT",
        _NOTE + "/speakers/{label}",
        a.SpeakerArgs,
        lambda x, _: _speaker(x),
        "회의 화자 라벨 하나를 사람에게 지정합니다. 실행 전에 사용자 승인을 받습니다.",
        "화자를 지정했습니다.",
    ),
    _op(
        "heymoa_assign_segment_speaker",
        SPEAKERS,
        "PUT",
        _NOTE + "/segments/{segment_id}/speaker",
        a.SegmentSpeakerArgs,
        lambda x, _: _speaker(x),
        "전사 발언 하나의 화자를 바꿉니다. 실행 전에 사용자 승인을 받습니다.",
        "발언의 화자를 바꿨습니다.",
    ),
    _op(
        "heymoa_mark_notification_read",
        NOTIFICATIONS,
        "PUT",
        "/internal/v1/notifications/{notification_id}/read",
        a.NotificationArgs,
        _no_body,
        "알림 하나를 읽음으로 둡니다. 실행 전에 사용자 승인을 받습니다.",
        "알림을 읽음으로 뒀습니다.",
    ),
    _op(
        "heymoa_send_note_result_mail",
        MAIL,
        "POST",
        _NOTE + "/result-mails",
        a.MailArgs,
        _mail,
        "회의 결과 메일을 보냅니다. 본문은 그대로 나가며 보낸 메일은 거둘 수 없습니다. "
        "실행 전에 사용자 승인을 받습니다.",
        "회의 결과 메일을 접수했습니다.",
    ),
)
"""server `AgentWriteOperation` 에서 안건 쓰기 셋(APP-1054 에서 정본이 안건 행으로 옮김)을 뺀 17개입니다. 시험이 이름 목록을 대조합니다."""
