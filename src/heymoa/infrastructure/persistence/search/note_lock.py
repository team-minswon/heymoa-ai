"""한 회의의 전사 단위를 고치는 쓰기를 한 줄로 세우는 트랜잭션 잠금입니다."""

from sqlalchemy import func, select

from heymoa.infrastructure.persistence.database.transaction import current_session

__all__ = ["lock_note"]


def lock_note(note_id: str) -> None:
    """트랜잭션이 끝날 때 풀립니다. 실시간 배치 기록과 회의 뒤 재적재가 같은 잠금을 씁니다."""
    current_session().execute(select(func.pg_advisory_xact_lock(func.hashtext(note_id))))
