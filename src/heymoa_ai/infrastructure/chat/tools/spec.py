"""도구 하나의 선언.

**provider 모듈이 `SPECS`로 이것들을 내놓습니다.** 레지스트리는 그걸 모을 뿐
어떤 도구가 있는지 미리 알지 않습니다.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.tools.result import ToolResult
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["MODEL_NAME_PATTERN", "ToolReturn", "ToolSpec"]

ToolReturn = tuple[str, ToolResult]
"""`response_format="content_and_artifact"` 도구의 반환 형태입니다."""

MODEL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
"""**OpenAI가 도구 이름에 점을 허용하지 않습니다.** `notes.list`를 그대로 바인딩하면
첫 요청이 400입니다. 가짜 모델은 이름을 검증하지 않아 실제 provider에서만 드러납니다.
"""


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    """계약이 쓰는 이름입니다 (`linear.create_issue`). SSE 이벤트에 이 값이 나갑니다."""
    kind: Literal["read", "write"]
    """`write`면 승인 게이트가 자동으로 걸립니다."""
    credential: str | None
    """`toolCredentials`의 키입니다. 내부 도구는 `None`입니다."""
    build: Callable[[ChatDeps], BaseTool]
    """함수인 이유는 `SPECS`가 모듈 상수라 클라이언트·저장소를 import 시점에 못 알아서입니다."""
    max_chars: int = 4000
    """결과 상한입니다. **도구 결과는 checkpoint에 남아 후속 턴 프롬프트에 계속 실립니다** —
    긴 회의 하나를 읽는 것만으로 이후가 영원히 커집니다. 자를 때는 행 단위입니다.
    """

    @property
    def provider(self) -> str:
        """계약 이름의 앞부분입니다 (`linear.create_issue` → `linear`). profile이 이 단위로 고릅니다.

        **`ToolSpec`은 profile 이름을 모릅니다** — 알면 도구가 대화 종류에 묶입니다.
        """
        return self.name.split(".")[0]

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다 — provider가 점을 거절합니다."""
        return self.name.replace(".", "_")
