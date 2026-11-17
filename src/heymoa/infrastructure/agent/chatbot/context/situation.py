"""턴마다 바뀌는 상황 블록입니다. 이력 뒤, 이번 질문 바로 앞에 끼웁니다."""

from collections.abc import Mapping, Sequence

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.rendering.data_tags import fence

__all__ = ["SITUATION", "before_question", "situation_block"]

SITUATION = "situation"


def situation_block(turn: ChatTurn, references: ChatReferences, phrases: Mapping[str, str]) -> str:
    """이번 턴의 상황 블록을 만듭니다.

    회의 상태와 분석 흐름은 문구 파일의 말로 옮기고, 모르는 값은 그대로 싣습니다.

    Returns:
        실을 것이 없으면 빈 문자열입니다.
    """
    lines = []
    if turn.requested_by:
        lines.append(phrases["chat/situation/requested_by"].format(name=turn.requested_by))
    if turn.requested_at is not None:
        at = turn.requested_at.isoformat(timespec="minutes")
        lines.append(phrases["chat/situation/requested_at"].format(at=at))
    if turn.note_states:
        lines.append(phrases["chat/situation/note_states"])
        lines.extend(
            f"- [{references.notes.label_of(each.note_id)}] "
            f"{_word(phrases, 'meeting', each.meeting_status)} · "
            f"{_word(phrases, 'flow', each.analysis_flow_status)}"
            for each in turn.note_states
        )
    return fence(SITUATION, "\n".join(lines))


def _word(phrases: Mapping[str, str], group: str, value: str) -> str:
    return phrases.get(f"chat/situation/{group}/{value}", value)


def before_question(messages: Sequence[AnyMessage], block: str) -> list[AnyMessage]:
    """이번 턴 사람 메시지 바로 앞에 블록을 끼운 사본을 돌려줍니다. 원본은 바꾸지 않습니다."""
    copied = list(messages)
    if not block:
        return copied
    at = max(
        (index for index, each in enumerate(copied) if isinstance(each, HumanMessage)), default=0
    )
    copied.insert(at, SystemMessage(block))
    return copied
