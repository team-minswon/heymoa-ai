"""한 회의의 전사 단위를 고치는 쓰기를 한 줄로 세우는 트랜잭션 잠금입니다."""

from collections.abc import Sequence

from sqlalchemy import func, select, text

from heymoa.infrastructure.persistence.database.transaction import current_session

__all__ = ["lock_note"]


def lock_note(note_id: str) -> None:
    """트랜잭션이 끝날 때 풀립니다. 실시간 배치 기록과 회의 뒤 재적재가 같은 잠금을 씁니다."""
    current_session().execute(select(func.pg_advisory_xact_lock(func.hashtext(note_id))))


def lock_notes(note_ids: Sequence[str]) -> None:
    """참조 회의 삭제와 입력 보관을 같은 순서로 잠급니다."""
    current_session().execute(
        text(
            "SELECT pg_advisory_xact_lock(lock_key) FROM "
            "(SELECT DISTINCT hashtext(note_id) AS lock_key "
            "FROM unnest(CAST(:note_ids AS text[])) AS note_id ORDER BY lock_key) ordered_notes"
        ),
        {"note_ids": list(note_ids)},
    )
