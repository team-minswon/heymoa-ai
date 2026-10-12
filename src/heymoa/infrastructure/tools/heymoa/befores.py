"""고치는 쓰기의 바뀌기 전 값을 server 에서 읽습니다. 승인 카드 직전에 한 번 읽고, 카드와 실행이 같은 값을 씁니다.

돌려주는 값은 server 요청 본문의 칸 이름(`content`·`due`·`assignee`·`taskStatus`·`included`·`title`)을 키로 합니다.
일괄 쓰기는 항목 순서대로의 목록입니다. 대상을 못 찾거나 못 읽으면 `None` 이고, 그 쓰기는 보내지 않습니다.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi, AgentApiError

__all__ = ["PREPARES"]

logger = logging.getLogger(__name__)

type Prepare = Callable[[Mapping[str, Any], AgentApi, AgentContext], Awaitable[Any]]

_TASK_ASSIGNEE = ("type", "id", "label", "noteId")
_REVIEW_ASSIGNEE = ("type", "id", "label")
"""요청 본문의 담당 칸이 받는 키입니다. 읽은 값의 이름·사진은 싣지 않습니다."""


def _trim(assignee: Any, keys: Sequence[str]) -> dict[str, Any] | None:
    if not isinstance(assignee, Mapping):
        return None
    return {key: assignee[key] for key in keys if assignee.get(key) is not None}


def _find(rows: Any, key: str, wanted: Any) -> Mapping[str, Any] | None:
    return next(
        (row for row in rows or () if isinstance(row, Mapping) and row.get(key) == wanted), None
    )


def _task(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "content": row.get("content"),
        "due": row.get("due"),
        "assignee": _trim(row.get("assignee"), _TASK_ASSIGNEE),
        "taskStatus": row.get("taskStatus"),
    }


def _review_item(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "content": row.get("content"),
        "due": row.get("due"),
        "assignee": _trim(row.get("assignee"), _REVIEW_ASSIGNEE),
        "included": row.get("included"),
    }


async def _note(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    data = await api.read("/internal/v1/notes/{note_id}", context.turn, args)
    return {"title": data.get("title")} if isinstance(data, Mapping) else None


async def _agenda(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    data = await api.read("/internal/v1/notes/{note_id}/agendas", context.turn, args)
    row = _find(
        data.get("agendas") if isinstance(data, Mapping) else None, "agendaId", args["agenda_id"]
    )
    return {"content": row.get("content")} if row is not None else None


async def _review_rows(note_id: Any, api: AgentApi, context: AgentContext) -> Any:
    path = "/internal/v1/notes/{note_id}/meeting-review"
    data = await api.read(path, context.turn, {"note_id": note_id})
    return data.get("items") if isinstance(data, Mapping) else None


async def _review(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    rows = await _review_rows(args["note_id"], api, context)
    return _review_item(_find(rows, "itemId", args["item_id"]))


async def _reviews(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    rows = await _review_rows(args["note_id"], api, context)
    found = [_review_item(_find(rows, "itemId", item.get("item_id"))) for item in args["items"]]
    return None if any(each is None for each in found) else found


async def _task_rows(project_id: Any, api: AgentApi, context: AgentContext) -> Any:
    path = "/internal/v1/workspaces/{workspace_id}/projects/{project_id}/tasks"
    data = await api.read(path, context.turn, {"project_id": project_id})
    return data.get("tasks") if isinstance(data, Mapping) else None


async def _one_task(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    rows = await _task_rows(args["project_id"], api, context)
    return _task(_find(rows, "taskId", args["task_id"]))


async def _tasks(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    rows_by_project: dict[Any, Any] = {}
    found = []
    for item in args["items"]:
        project = item.get("project_id")
        if project not in rows_by_project:
            rows_by_project[project] = await _task_rows(project, api, context)
        found.append(_task(_find(rows_by_project[project], "taskId", item.get("task_id"))))
    return None if any(each is None for each in found) else found


async def _mail(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
    """메일 받는 사람의 이름과 id 입니다. 지정한 멤버 중 워크스페이스에 없는 사람이 있으면 못 읽은 것입니다.

    참석자 전원은 server 와 같이 회의 참석자 중 지금 워크스페이스 멤버인 사람만입니다 — 떠난 사람까지 보내면
    server 가 명단이 바뀌었다고 거절합니다.
    """
    data = await api.read("/internal/v1/workspaces/{workspace_id}/members", context.turn)
    members = {
        row.get("userId"): row.get("name")
        for row in (data.get("members") if isinstance(data, Mapping) else None) or ()
        if isinstance(row, Mapping)
    }
    if args.get("audience") == "USERS":
        wanted = list(args.get("user_ids") or ())
        if not wanted or any(each not in members for each in wanted):
            return None
        return {"recipients": [members[each] for each in wanted], "userIds": wanted}
    note = await api.read("/internal/v1/notes/{note_id}", context.turn, args)
    people = {
        row["userId"]: row.get("name")
        for row in (note.get("participants") if isinstance(note, Mapping) else None) or ()
        if isinstance(row, Mapping) and row.get("userId") in members
    }
    if not people:
        return None
    return {"recipients": list(people.values()), "userIds": list(people)}


def _roster(field: str, row_key: str) -> Prepare:
    """지금 참석 명단의 id 입니다. 카드가 새 명단과 견줘 든·빠진·남은 사람을 적습니다."""

    async def read(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
        note = await api.read("/internal/v1/notes/{note_id}", context.turn, args)
        rows = (note.get("participants") if isinstance(note, Mapping) else None) or ()
        return {
            field: [row[row_key] for row in rows if isinstance(row, Mapping) and row.get(row_key)]
        }

    return read


def _guarded(read: Prepare) -> Prepare:
    """못 읽으면 `None` 입니다. 모양이 틀린 인자도 같습니다 — 그 쓰기는 보내지 않고 도구 오류로 끝납니다."""

    async def prepare(args: Mapping[str, Any], api: AgentApi, context: AgentContext) -> Any:
        try:
            return await read(args, api, context)
        except AgentApiError as error:
            logger.info("바뀌기 전 값을 못 읽었습니다: failure=%s", error.failure)
            return None
        except (KeyError, TypeError, AttributeError):
            return None

    return prepare


PREPARES: Mapping[str, Prepare] = {
    "heymoa_update_note": _guarded(_note),
    "heymoa_update_agenda": _guarded(_agenda),
    "heymoa_delete_agenda": _guarded(_agenda),
    "heymoa_update_review_item": _guarded(_review),
    "heymoa_batch_update_review_items": _guarded(_reviews),
    "heymoa_update_task": _guarded(_one_task),
    "heymoa_batch_update_tasks": _guarded(_tasks),
    "heymoa_send_note_result_mail": _guarded(_mail),
    "heymoa_replace_note_participants": _guarded(_roster("userIds", "userId")),
    "heymoa_replace_note_guest_participants": _guarded(_roster("guestIds", "guestId")),
}
"""카드 전에 값을 읽는 쓰기입니다. 안건 지우기는 지울 내용을, 메일은 받는 사람을, 명단 교체는 지금 명단을
카드에 보이려고 읽습니다."""
