"""도구 하나의 선언. provider 모듈이 `SPECS`로 내놓고 카탈로그가 모읍니다."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from langchain_core.tools import BaseTool

if TYPE_CHECKING:
    from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["MODEL_NAME_PATTERN", "ToolSpec"]

MODEL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
"""모델에게 보이는 이름의 허용 형태입니다. 점이 있으면 첫 요청부터 400입니다."""


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    """계약 이름입니다 (`linear.create_issue`). SSE 사건에 이 값이 나갑니다."""

    bundle: str
    """묶음 이름입니다 (`linear.issues`). intent와 profile의 `tools:`가 이 단위로 고릅니다."""

    kind: Literal["read", "write"]
    """`write`면 실행 전에 승인 게이트를 지납니다."""

    credential: str | None
    """`toolCredentials`의 키입니다. 없으면 연동 없이 쓰는 내부 도구입니다."""

    build: Callable[["ToolDeps"], BaseTool]

    max_chars: int = 4000
    """결과 상한입니다. 도구 결과는 checkpoint에 남아 이후 턴에 계속 실리므로
    상한이 없으면 긴 조회 하나가 대화를 영원히 무겁게 합니다."""

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다."""
        return self.name.replace(".", "_")
