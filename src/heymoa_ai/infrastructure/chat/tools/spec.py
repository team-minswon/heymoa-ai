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
"""**OpenAI가 도구 이름에 점을 허용하지 않습니다.**

`notes.list`를 그대로 바인딩하면 첫 요청이 400으로 죽습니다:
`Invalid 'tools[0].function.name': string does not match pattern`.
가짜 모델은 이름을 검증하지 않아서 테스트가 못 잡고, 실제 provider에 붙는 순간 드러납니다.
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
    """**함수인 이유**는 도구가 클라이언트·저장소를 물어야 하는데 `SPECS`는 모듈 수준
    상수라 그것들을 import 시점에 못 알기 때문입니다."""
    max_chars: int = 4000
    """결과 상한입니다. **도구 결과는 checkpoint에 남아 그 chat의 모든 후속 턴
    프롬프트에 계속 실립니다.** 긴 회의 하나를 읽는 것만으로 이후가 영원히 커집니다.

    자를 때는 **행 단위**입니다. 목록 결과의 id를 품은 행을 반토막 내면 모델이 다음
    도구 호출을 못 합니다.
    """

    @property
    def provider(self) -> str:
        """계약 이름의 앞부분입니다 (`linear.create_issue` → `linear`).

        profile이 이 단위로 도구를 고릅니다. **`ToolSpec`이 profile 이름을 알지
        않습니다** — 알면 도구가 대화 종류에 묶여서 provider를 재사용할 수 없습니다.
        """
        return self.name.split(".")[0]

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다 — provider가 점을 거절합니다."""
        return self.name.replace(".", "_")
