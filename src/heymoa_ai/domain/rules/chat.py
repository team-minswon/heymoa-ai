"""채팅 한 턴이 어느 profile로 도는지 정합니다.

**판정만 여기 있습니다.** profile의 내용(프롬프트·도구 집합)은 infrastructure가 갖고,
domain은 키까지만 정합니다 — 그것이 프레임워크를 지워도 참인 부분입니다.
"""

from typing import Literal

from heymoa_ai.domain.entities.chat import ChatKind, ChatScope

__all__ = ["ProfileKey", "profile_key"]

ProfileKey = Literal["workspace", "meeting", "note"]


def profile_key(chat_kind: ChatKind, scope: ChatScope) -> ProfileKey:
    """`(chatKind, scope)` 조합이 profile을 정합니다.

    **`scope`만으로는 안 갈립니다** — 공유 챗봇과 노트 스코프 개인 챗봇이 둘 다
    `scope=note`로 옵니다. 기획 §3.2가 "진행 중인 회의에 대한 개인 챗봇 질문도 가능하다"고
    정해서 `meetingStatus`로 대신 가를 수도 없습니다.
    """
    if scope == "workspace":
        return "workspace"
    return "meeting" if chat_kind == "shared" else "note"
