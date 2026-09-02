"""이름 → 그 provider의 규칙. **등록은 한 줄입니다.**

공통 골격(`loop.py`)이 대부분을 처리하고, 여기 등록된 것만 자기 규칙을 얹습니다.
등록하지 않은 provider도 그대로 돕니다 — yml에 블록만 더하면 됩니다.

provider 하나를 더할 때 고치는 곳이 아래 표 한 줄입니다. 골격 자체가 달라지는
provider가 생기면 그때 `Builder`를 여기 하나 더 답니다.
"""

from collections.abc import Mapping

from heymoa.infrastructure.agent.chatbot.providers import github, linear
from heymoa.infrastructure.agent.chatbot.providers.guard import Guard, allow_all

__all__ = ["GUARDS", "guard_for"]

GUARDS: Mapping[str, Guard] = {
    linear.NAME: linear.guard_call,
    github.NAME: github.guard_call,
}


def guard_for(name: str) -> Guard:
    return GUARDS.get(name, allow_all)
