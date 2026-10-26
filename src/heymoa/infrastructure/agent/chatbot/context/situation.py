"""턴마다 바뀌는 상황 블록입니다. 이력 뒤, 이번 질문 바로 앞에 끼웁니다.

요청자, 턴을 시작한 시각, 범위 노트의 상태처럼 턴마다 달라지는 것을 싣습니다. 지도 자리(이력 앞)에
두면 시각이 매 턴 바뀌어 그 뒤의 이력 전체가 캐시에서 빠집니다. checkpoint 의 이력에는 남기지
않습니다 — 남기면 지난 턴의 상황이 이력에 쌓여 이번 턴의 상황과 섞입니다.
"""

from collections.abc import Mapping, Sequence

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.rendering.data_tags import fence

__all__ = ["SITUATION", "before_question", "situation_block"]

SITUATION = "situation"


def situation_block(turn: ChatTurn, references: ChatReferences, phrases: Mapping[str, str]) -> str:
    """이번 턴의 상황입니다. 실을 것이 없으면 빈 문자열입니다.

    회의 상태(server `meetingStatus`)와 분석 흐름(`MeetingAnalysisFlowResponse.status`)은 문구 파일의 말로
    옮기고, 모르는 값은 그대로 싣습니다.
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
    """이번 턴 사람 메시지 바로 앞에 블록을 끼운 사본입니다. 원본은 안 바뀝니다.

    같은 턴의 다음 왕복과 승인 뒤 재개 조각도 같은 자리에 끼워, 지난 턴까지의 이력은 캐시가 먹습니다.
    """
    copied = list(messages)
    if not block:
        return copied
    at = max(
        (index for index, each in enumerate(copied) if isinstance(each, HumanMessage)), default=0
    )
    copied.insert(at, SystemMessage(block))
    return copied
