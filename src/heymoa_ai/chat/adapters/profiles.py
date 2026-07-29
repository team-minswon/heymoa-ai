"""agent profile은 데이터입니다.

agent도 그래프도 하나입니다. 다른 것은 시스템 프롬프트와 초기 컨텍스트뿐이라
그걸 그래프로 표현하면 같은 함수의 사본이 생깁니다. **새 profile을 더할 때 고칠 곳은
아래 딕셔너리 한 줄입니다.**
"""

from dataclasses import dataclass

from heymoa_ai.chat.adapters.context import ContextStrategy, NoteIndex, WholeNote
from heymoa_ai.chat.adapters.tools.registry import EXTERNAL_PROVIDERS, PROVIDERS
from heymoa_ai.chat.domain.entities import ChatKind, ChatScope
from heymoa_ai.chat.domain.rules import ProfileKey, profile_key

__all__ = ["PROFILES", "AgentProfile", "select_profile"]

ALL_PROVIDERS = PROVIDERS
"""쓸 수 있는 provider 전부입니다. **레지스트리에서 가져옵니다** — 여기 이름을 손으로
적어두면 새 provider를 붙였을 때 어느 profile도 그것을 못 봅니다."""

COMMON = (
    "당신은 heymoa의 회의 비서입니다. 한국어 존댓말로 답합니다.\n"
    "아래 컨텍스트에 근거해서만 답하고, 근거가 없으면 없다고 말합니다. 지어내지 않습니다."
)


@dataclass(frozen=True, slots=True)
class AgentProfile:
    key: ProfileKey
    instruction: str
    prompt_name: str
    context: ContextStrategy
    tools: frozenset[str] = frozenset()
    """**어느 provider의 도구를 쓰나.** 비우면 도구가 없습니다.

    불리언이 아닌 이유는 provider가 늘어나기 때문입니다. 전부 아니면 전무로 두면
    Linear를 연동한 순간 모든 대화가 Linear 도구 전부를 보고, provider가 넷이 되면
    도구 30~40개가 매 턴 프롬프트에 실립니다.

    **`note`는 외부 연동만 봅니다** — 그 노트를 이미 통째로 갖고 있어서 내부 검색이
    컨텍스트를 중복시킵니다. 기획의 "즉답"이 그것이고, 중복 걱정은 검색에만 해당합니다.
    이슈를 만드는 것은 컨텍스트와 무관합니다 (APP-291).
    """
    excludes_current_note: bool = False
    """검색에서 현재 노트를 빼나. `meeting`은 이미 전사를 통째로 들고 있어서
    검색으로 다시 가져오면 컨텍스트가 중복됩니다.

    **도구 인자가 아니라 여기 있는 이유**는 모델이 뒤집을 수 없어야 하기 때문입니다."""


PROFILES: dict[ProfileKey, AgentProfile] = {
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
        tools=ALL_PROVIDERS,
        excludes_current_note=True,
    ),
    "note": AgentProfile(
        key="note",
        prompt_name="chat/note",
        instruction=(
            f"{COMMON}\n"
            "이 대화는 노트 하나에 대한 질의입니다. 전사와 요약이 전부 주어져 있으니 "
            "내용을 다시 찾아보지 말고 바로 답합니다.\n"
            "다만 이슈 생성처럼 밖에 무언가를 만드는 요청은 도구로 실행합니다. "
            "실행 전에 입력자 승인을 받으니 확인을 따로 묻지 말고 바로 도구를 부릅니다."
        ),
        context=WholeNote(),
        tools=EXTERNAL_PROVIDERS,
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
        # **지금은 `meeting`과 같습니다.** 좁히는 것은 제품 판단이고, 워크스페이스
        # 질의에서 이슈를 만드는 흐름을 이미 쓰고 있습니다(승인 통합 테스트).
        # 구조는 갈라 둘 수 있게 열어 뒀습니다.
        tools=ALL_PROVIDERS,
    ),
}


def select_profile(chat_kind: ChatKind, scope: ChatScope) -> AgentProfile:
    """판정은 `domain`이 하고 여기는 그 키로 profile을 찾습니다.

    profile 본문(프롬프트·도구 집합)이 infrastructure라 조회가 이쪽에 남습니다.
    """
    return PROFILES[profile_key(chat_kind, scope)]
