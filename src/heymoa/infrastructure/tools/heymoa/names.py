"""승인 카드와 쓰기 결과에 적을 대상의 이름을 읽습니다.

돌려주는 값은 id → 이름입니다. 못 읽은 이름은 빠지고 쓰기는 막지 않습니다.
"""

import logging
import re
import unicodedata
from collections.abc import Iterator, Mapping
from typing import Any

from heymoa.infrastructure.server.agent_api import AgentApi, AgentApiError
from heymoa.infrastructure.tools.heymoa.args import TSID
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["ID_FIELDS", "NAME_CHARS", "UNNAMED", "read_names", "short_name", "tail_of"]

logger = logging.getLogger(__name__)

ID_FIELDS = frozenset(
    {
        "note_id",
        "project_id",
        "item_id",
        "task_id",
        "segment_id",
        "notification_id",
        "projectId",
        "taskId",
        "itemId",
        "userId",
        "guestId",
        "participantId",
        "userIds",
        "guestIds",
        "expectedUserIds",
        "noteId",
        "user_id",
        "guest_id",
        "participant_id",
        "user_ids",
        "guest_ids",
        "id",
    }
)
"""값이 id 인 칸입니다. 카드는 이 칸의 값만 이름으로 바꿉니다."""

NAME_CHARS = 40
"""카드에 적는 이름의 글자 수 상한입니다."""

UNNAMED = "이름을 확인하지 못한 대상"
"""이름을 못 읽은 id 대신 카드에 적는 말입니다."""

_TSID = re.compile(TSID.strip("^$"))

TAIL = 4
"""이름이 같은 대상을 가를 때 붙이는 id 끝자리 수입니다."""

type _Seen = dict[str, tuple[str, str]]
"""id → (읽은 칸, 이름) 입니다."""


def tail_of(server_id: str) -> str:
    """이름이 겹치거나 없는 대상을 가르는 짧은 표식(「…T02」)을 만듭니다."""
    return f"…{server_id[-TAIL:]}"


async def read_names(
    args: Mapping[str, Any], before: Any, api: AgentApi, context: AgentContext
) -> dict[str, str]:
    """인자와 바뀌기 전 값에 든 id 의 이름을 읽습니다. 못 읽은 것은 빠집니다."""
    wanted = set(_ids(args)) | set(_ids(before))
    names: _Seen = {}
    if not wanted:
        return {}
    turn = context.turn
    note_id = args.get("note_id")
    if isinstance(note_id, str):
        note = await _safe(api.read("/internal/v1/notes/{note_id}", turn, {"note_id": note_id}))
        _take(names, [note], "noteId", "title")
        _take(names, _rows(note, "participants"), "participantId", "name")
        _take(names, _rows(note, "participants"), "userId", "name")
        _take(names, _rows(note, "participants"), "guestId", "name")
        if "item_id" in args or _has(args, "item_id"):
            path = "/internal/v1/notes/{note_id}/meeting-review"
            review = await _safe(api.read(path, turn, {"note_id": note_id}))
            _take(names, _rows(review, "items"), "itemId", "content")
    for other in sorted({each for each in _values(args, "note_id") if isinstance(each, str)}):
        if other != note_id:
            path = "/internal/v1/notes/{note_id}"
            _take(names, [await _safe(api.read(path, turn, {"note_id": other}))], "noteId", "title")
    projects = {each for each in _values(args, "project_id") if isinstance(each, str)}
    if projects:
        path = "/internal/v1/workspaces/{workspace_id}/projects"
        _take(names, _rows(await _safe(api.read(path, turn)), "projects"), "projectId", "name")
    if "task_id" in args or _has(args, "task_id"):
        path = "/internal/v1/workspaces/{workspace_id}/projects/{project_id}/tasks"
        for project in sorted(projects):
            tasks = await _safe(api.read(path, turn, {"project_id": project}))
            _take(names, _rows(tasks, "tasks"), "taskId", "content")
    if wanted - names.keys():
        path = "/internal/v1/workspaces/{workspace_id}/members"
        _take(names, _rows(await _safe(api.read(path, turn)), "members"), "userId", "name")
    if wanted - names.keys():
        path = "/internal/v1/workspaces/{workspace_id}/guests"
        _take(names, _rows(await _safe(api.read(path, turn)), "guests"), "guestId", "displayName")
    return _distinct(names, wanted)


def _distinct(names: _Seen, wanted: set[str]) -> dict[str, str]:
    """읽은 행 전체에서 이름이 겹치는 대상에 id 끝자리를 붙입니다."""
    counts: dict[tuple[str, str], int] = {}
    for seen in names.values():
        counts[_kind(seen)] = counts.get(_kind(seen), 0) + 1
    return {
        key: f"{seen[1]} ({tail_of(key)})" if counts[_kind(seen)] > 1 else seen[1]
        for key, seen in names.items()
        if key in wanted
    }


def _kind(seen: tuple[str, str]) -> tuple[str, str]:
    """이름 겹침을 셀 종류를 돌려줍니다. 멤버와 손님은 한 종류입니다."""
    return ("person" if seen[0] in ("userId", "guestId") else seen[0], seen[1])


async def _safe(read: Any) -> Any:
    try:
        return await read
    except AgentApiError as error:
        logger.info("카드에 적을 이름을 못 읽었습니다: failure=%s", error.failure)
        return None


def _rows(data: Any, key: str) -> list[Mapping[str, Any]]:
    rows = data.get(key) if isinstance(data, Mapping) else None
    return [row for row in rows or () if isinstance(row, Mapping)]


def _take(names: _Seen, rows: Any, id_key: str, name_key: str) -> None:
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        key, name = row.get(id_key), row.get(name_key)
        if isinstance(key, str) and isinstance(name, str) and (short := short_name(name)):
            names.setdefault(key, (id_key, short))


def short_name(name: str) -> str:
    """이름을 한 줄의 보이는 글자로 폅니다.

    줄바꿈은 빈칸으로 바꾸고, 제어·서식 글자는 빼고, `→` 는 `->` 로 바꿉니다.
    """
    text = unicodedata.normalize("NFKC", name).replace("→", "->")
    kept = "".join(c for c in text if c.isspace() or not unicodedata.category(c).startswith("C"))
    flat = " ".join(kept.split())
    return flat if len(flat) <= NAME_CHARS else flat[: NAME_CHARS - 1] + "…"


def _ids(value: Any, field: str = "") -> Iterator[str]:
    """id 칸에 든 id 를 꺼냅니다. 본문 글은 보지 않습니다."""
    if isinstance(value, Mapping):
        for key, each in value.items():
            yield from _ids(each, str(key))
    elif isinstance(value, list):
        for each in value:
            yield from _ids(each, field)
    elif isinstance(value, str) and field in ID_FIELDS and _TSID.fullmatch(value):
        yield value


def _values(value: Any, field: str) -> Iterator[Any]:
    if isinstance(value, Mapping):
        for key, each in value.items():
            if key == field:
                yield each
            else:
                yield from _values(each, field)
    elif isinstance(value, list):
        for each in value:
            yield from _values(each, field)


def _has(value: Any, field: str) -> bool:
    return next(_values(value, field), None) is not None
