"""검색 도구가 받는 인자(질의 여럿, 좁힐 회의)를 읽습니다. 전사 검색과 명제 검색이 같은 규칙을 씁니다."""

from collections.abc import Sequence
from typing import Any

from heymoa.application.dto.notes import WorkspaceNotes
from heymoa.application.services.chat_references import ChatReferences

__all__ = ["MAX_QUERIES", "to_note_ids", "to_queries"]

MAX_QUERIES = 3
"""한 번에 받는 질의 수입니다. 도구 설명이 「1~3개」를 약속하고, 넘는 것은 버립니다."""


def to_queries(value: Any) -> list[str]:
    """검증 전 인자를 질의 목록으로 읽습니다. 빈 것과 겹친 것을 빼고 앞에서 `MAX_QUERIES` 개만 둡니다.

    문자열 하나가 오면 질의 하나로 읽습니다. 모델이 목록 대신 문자열을 넣어도 찾게 하려는 것입니다.
    """
    raw = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    cleaned = (" ".join(str(each).split()) for each in raw)
    return list(dict.fromkeys(each for each in cleaned if each))[:MAX_QUERIES]


def to_note_ids(
    labels: Sequence[str] | None, allowed: WorkspaceNotes, references: ChatReferences
) -> tuple[str, ...] | None:
    """`notes` 로 좁힌 회의 id 입니다. 안 줬으면 빈 묶음이고, 모르는 번호나 워크스페이스 밖이 섞이면 `None` 입니다."""
    if not labels:
        return ()
    ids = [references.notes.item_at(label) for label in labels]
    if any(each is None or not allowed.allows(each) for each in ids):
        return None
    return tuple(dict.fromkeys(each for each in ids if each is not None))
