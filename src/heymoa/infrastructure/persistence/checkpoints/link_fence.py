"""회의 중 연결의 checkpoint 쓰기를 그 회의의 담당 행으로 직렬화합니다."""

from typing import Any

from sqlalchemy import select

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.persistence.agendas.records import AgendaSettleProgressRecord
from heymoa.infrastructure.persistence.database.transaction import current_session

__all__ = ["require_link_owner"]


def require_link_owner(configurable: dict[str, Any]) -> None:
    """연결 실행이면 지금 담당이 이 실행인지 확인합니다.

    담당이 없는 채팅 · 관리 호출은 그대로 통과합니다.

    Raises:
        DomainError: 다른 실행이 담당을 넘겨받았을 때입니다.
    """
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
