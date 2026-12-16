"""검색 도구가 받는 인자(질의 여럿, 좁힐 회의)를 읽습니다."""

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from heymoa.application.dto.notes import WorkspaceNotesDto
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.exceptions import DomainError

__all__ = ["MAX_QUERIES", "run_queries", "to_note_ids", "to_queries"]

MAX_QUERIES = 3
"""한 번에 받는 질의 수입니다. 넘는 것은 버립니다."""


def to_queries(value: Any) -> list[str]:
    """검증 전 인자를 질의 목록으로 읽습니다.

    문자열 하나는 질의 하나로 읽고, 빈 것과 겹친 것을 뺀 뒤 앞에서 `MAX_QUERIES` 개만 둡니다.
    """
    raw = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    cleaned = (" ".join(str(each).split()) for each in raw)
    return list(dict.fromkeys(each for each in cleaned if each))[:MAX_QUERIES]


def to_note_ids(
    labels: Sequence[str] | None, allowed: WorkspaceNotesDto, references: ChatReferences
) -> tuple[str, ...] | None:
    """`notes` 로 좁힌 회의 id 를 돌려줍니다.

    Returns:
        안 줬으면 빈 묶음이고, 모르는 번호나 워크스페이스 밖 회의가 섞이면 `None` 입니다.
    """
    if not labels:
        return ()
    ids = [references.notes.item_at(label) for label in labels]
    if any(each is None or not allowed.allows(each) for each in ids):
        return None
    return tuple(dict.fromkeys(each for each in ids if each is not None))


async def run_queries[T](
    queries: Sequence[str], search: Callable[[str], Awaitable[list[T]]]
) -> tuple[list[list[T]], str]:
    """질의를 순서대로 실행하고 성공한 결과와 실패 안내를 돌려줍니다.

    Raises:
        DomainError: 모든 질의가 실패했을 때 첫 실패를 올립니다.
    """
    survived: list[list[T]] = []
    failures: list[tuple[int, str, DomainError]] = []
    for index, query in enumerate(queries, start=1):
        try:
            survived.append(await search(query))
        except DomainError as error:
            failures.append((index, query, error))
    if failures and not survived:
        raise failures[0][2]
    failed_queries = [{"order": index, "query": query} for index, query, _ in failures]
    notice = (
        f"일부 검색 질의가 실패했습니다. 실패한 질의(실행 순서와 검색어): "
        f"{json.dumps(failed_queries, ensure_ascii=False)}. "
        "성공한 질의의 결과만 실었으며, 실패한 질의는 확인하지 못했습니다. "
        "0건이어도 모든 질의를 확인한 결과가 아닙니다. 실패한 호출을 반복하지 않고 이 범위를 보고합니다."
        if failures
        else ""
    )
    return survived, notice
