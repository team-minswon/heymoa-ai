"""회의 중 연결의 checkpoint 쓰기를 그 회의의 담당과 같은 행으로 직렬화합니다(APP-1484).

담당이 넘어간 뒤 끊긴 옛 실행의 쓰기가 늦게 닿아도 새 담당의 thread 를 덮지 않습니다. 담당 잡기(`claim`)는
같은 행을 갱신하므로, 쓰기가 행을 읽은 뒤 담당이 바뀌는 일도 커밋 전까지 막힙니다.
"""

from typing import Any

from sqlalchemy import select

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.transaction import current_session

__all__ = ["require_link_owner"]


def require_link_owner(configurable: dict[str, Any]) -> None:
    """연결 실행이면 지금 담당이 이 실행인지 봅니다. 채팅·관리 호출은 담당이 없어 그대로 통과합니다."""
    owner = configurable.get("owner")
    if owner is None:
        return
    note_id = parse_tsid(configurable["thread_id"].partition(":")[0])
    held = current_session().scalar(
        select(AgendaSettleProgressRecord.lease_owner)
        .where(AgendaSettleProgressRecord.note_id == note_id)
        .with_for_update(read=True)
    )
    if held != parse_tsid(owner):
        raise DomainError("다른 태스크가 회의 중 연결을 넘겨받았습니다")
