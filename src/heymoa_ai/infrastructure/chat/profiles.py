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
    prompt_name: str
    context: ContextStrategy
    tools: bool = False
    """도구를 바인딩하나. **`note`는 안 붙입니다** — 그 노트를 이미 통째로 갖고 있어서
    검색이 컨텍스트를 중복시킵니다. 기획의 "즉답"이 이것입니다."""
    excludes_current_note: bool = False
    """검색에서 현재 노트를 빼나. `meeting`은 이미 전사를 통째로 들고 있어서
    검색으로 다시 가져오면 컨텍스트가 중복됩니다.

    **도구 인자가 아니라 여기 있는 이유**는 모델이 뒤집을 수 없어야 하기 때문입니다."""


PROFILES: dict[str, AgentProfile] = {
    "meeting": AgentProfile(
        key="meeting",
        prompt_name="chat/meeting",
        instruction=(
            f"{COMMON}\n"
            "이 대화는 **진행 중인 회의**의 공유 챗봇입니다. 전사가 매 턴 최신으로 주어집니다. "
            "논의를 정리하고, 액션아이템을 뽑고, 결정을 박제하는 것이 하는 일입니다. "
            "이슈를 만들어 달라는 요청이 오면 도구를 씁니다 — 실행 전에 입력자 승인을 받습니다."
        ),
        context=WholeNote(),
        tools=True,
        excludes_current_note=True,
    ),
    "note": AgentProfile(
        key="note",
        prompt_name="chat/note",
        instruction=(
            f"{COMMON}\n"
            "이 대화는 노트 하나에 대한 질의입니다. 전사와 요약이 전부 주어져 있으니 "
            "찾아보지 말고 바로 답합니다."
        ),
        context=WholeNote(),
    ),
    "workspace": AgentProfile(
        key="workspace",
        prompt_name="chat/workspace",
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
    """`(chatKind, scope)` 조합이 profile을 정합니다.

    **`scope`만으로는 안 갈립니다** — 공유 챗봇과 노트 스코프 개인 챗봇이 둘 다
    `scope=note`로 옵니다. 기획 §3.2가 "진행 중인 회의에 대한 개인 챗봇 질문도 가능하다"고
    정해서 `meetingStatus`로 대신 가를 수도 없습니다.
    """
    if scope == "workspace":
        return PROFILES["workspace"]
    return PROFILES["meeting" if chat_kind == "shared" else "note"]
