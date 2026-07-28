"""도메인 이벤트 → 계약 wire 이벤트.

변환이 이쪽에 있는 이유는 레이어 계약입니다 — infrastructure가 presentation을 import할 수
없습니다.

**이 파일은 새 이벤트가 생겨도 안 고칩니다.** 짝은 wire 모델이 `source`로 선언하고
필드 이름은 snake → camel로 기계 변환합니다.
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
    """도메인 이벤트를 계약 형식으로 옮깁니다.

    짝이 없으면 `KeyError`가 납니다 — 도메인 이벤트만 더하고 wire 모델을 안 만든 경우인데,
    그 이벤트를 처음 흘리기 전에 `test_chat_event_contract`가 먼저 잡습니다.
    """
    wire = _BY_SOURCE[type(event)]
    return wire(**{wire_name(f.name): getattr(event, f.name) for f in fields(event)})
