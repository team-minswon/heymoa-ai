"""도메인 이벤트 → 계약 wire 이벤트.

**새 이벤트가 생겨도 이 파일은 안 고칩니다.** 짝은 wire 모델이 `source`로 선언하고
필드는 snake → camel로 기계 변환합니다.
"""

from dataclasses import fields

from heymoa_ai.domain.entities.chat import ChatTurnEvent
from heymoa_ai.presentation.schemas.chat_events import AnyChatEvent, ChatEventWire

__all__ = ["to_wire"]

_BY_SOURCE: dict[type, type[AnyChatEvent]] = {wire.source: wire for wire in ChatEventWire}


def wire_name(field_name: str) -> str:
    """계약이 camelCase라 도메인의 snake_case를 옮깁니다. 여덟 이벤트 전부 이 규칙만 씁니다."""
    head, *rest = field_name.split("_")
    return head + "".join(word.capitalize() for word in rest)


def to_wire(event: ChatTurnEvent) -> AnyChatEvent:
    """짝이 없으면 `KeyError`입니다. 흘리기 전에 `test_chat_event_contract`가 먼저 잡습니다."""
    wire = _BY_SOURCE[type(event)]
    return wire(**{wire_name(f.name): getattr(event, f.name) for f in fields(event)})
