"""agent profile은 데이터입니다.

agent도 그래프도 하나입니다. 다른 것은 시스템 프롬프트와 초기 컨텍스트뿐이라
그걸 그래프로 표현하면 같은 함수의 사본이 생깁니다. **새 profile을 더할 때 고칠 곳은
아래 딕셔너리 한 줄입니다.**
"""

from dataclasses import dataclass

from heymoa_ai.domain.entities.chat import ChatKind, ChatScope
from heymoa_ai.infrastructure.chat.context import ContextStrategy, NoteIndex, WholeNote

__all__ = ["PROFILES", "AgentProfile", "select_profile"]

COMMON = (
    "당신은 heymoa의 회의 비서입니다. 한국어 존댓말로 답합니다.\n"
    "아래 컨텍스트에 근거해서만 답하고, 근거가 없으면 없다고 말합니다. 지어내지 않습니다."
)


@dataclass(frozen=True, slots=True)
class AgentProfile:
    key: str
    instruction: str
    context: ContextStrategy
    tools: bool = False
    """도구를 바인딩하나. **`note`는 안 붙입니다** — 그 노트를 이미 통째로 갖고 있어서
    검색이 컨텍스트를 중복시킵니다. 기획의 "즉답"이 이것입니다."""


PROFILES: dict[str, AgentProfile] = {
    "note": AgentProfile(
        key="note",
        instruction=(
            f"{COMMON}\n"
            "이 대화는 노트 하나에 대한 질의입니다. 전사와 요약이 전부 주어져 있으니 "
            "찾아보지 말고 바로 답합니다."
        ),
        context=WholeNote(),
    ),
    "workspace": AgentProfile(
        key="workspace",
        instruction=(
            f"{COMMON}\n"
            "이 대화는 워크스페이스 전체에 대한 질의입니다. 노트 목록만 주어져 있어 "
            "본문은 모릅니다. 목록에서 답할 수 있는 것만 답하고, 본문이 필요하면 "
            "어느 노트를 봐야 하는지 말합니다."
        ),
        context=NoteIndex(),
        tools=True,
    ),
}


def select_profile(chat_kind: ChatKind, scope: ChatScope) -> AgentProfile:
    """지금은 `scope`만 봅니다.

    `(shared, note)`가 `meeting` profile로 가는 것은 APP-79입니다. 지금 그 분기를 넣으면
    갈 곳 없는 profile 키가 생깁니다 — `chat_kind`를 인자로 받아두는 것까지가 여기 몫입니다.
    """
    return PROFILES["workspace" if scope == "workspace" else "note"]
