"""도구 레지스트리.

**`ToolSpec`이 경계입니다.** 새 도구를 더할 때 고칠 곳은 `TOOLS` 목록 한 줄이고,
MCP를 붙이게 되면 "`ToolSpec`을 만드는 어댑터" 구현 하나로 들어옵니다.

`kind`는 승인 게이트가, `credential`은 바인딩 필터가 씁니다. APP-108에서 값 없이 먼저
그어두고 APP-79에서 채웠습니다 — 나중에 넣었다면 도구 셋을 다시 다 손대야 했습니다.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.tools.external import (
    build_github_create_issue,
    build_linear_create_issue,
    build_linear_search_issues,
)
from heymoa_ai.infrastructure.chat.tools.notes import build_notes_list, build_notes_read
from heymoa_ai.infrastructure.chat.tools.search import build_transcripts_search
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["TOOLS", "WRITE_TOOLS", "ToolSpec", "tools_for"]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    kind: Literal["read", "write"]
    """`write`면 APP-79의 승인 게이트가 자동으로 걸립니다."""
    credential: str | None
    """`toolCredentials`의 키입니다. 내부 도구는 `None`입니다."""
    build: Callable[[ChatDeps], BaseTool]
    """**함수인 이유**는 도구가 클라이언트·저장소를 물어야 하는데 `TOOLS`는 모듈 수준
    상수라 그것들을 import 시점에 못 알기 때문입니다."""


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(name="notes.list", kind="read", credential=None, build=build_notes_list),
    ToolSpec(name="notes.read", kind="read", credential=None, build=build_notes_read),
    ToolSpec(
        name="transcripts.search", kind="read", credential=None, build=build_transcripts_search
    ),
    ToolSpec(
        name="linear.search_issues",
        kind="read",
        credential="linear",
        build=build_linear_search_issues,
    ),
    ToolSpec(
        name="linear.create_issue",
        kind="write",
        credential="linear",
        build=build_linear_create_issue,
    ),
    ToolSpec(
        name="github.create_issue",
        kind="write",
        credential="github",
        build=build_github_create_issue,
    ),
)

WRITE_TOOLS: frozenset[str] = frozenset(s.name for s in TOOLS if s.kind == "write")
"""승인 게이트가 이 집합에 걸립니다. **실행 노드에서 봅니다** — 바인딩 단계에 걸면
모델이 이름을 지어내 부르는 경로로 우회됩니다 (APP-108 리뷰).
"""


def tools_for(deps: ChatDeps, credentials: Mapping[str, str]) -> list[BaseTool]:
    """**연동 안 된 도구는 모델에게 아예 안 보입니다.**

    없는 도구를 부르고 실패하는 것보다 낫습니다. Linear·GitHub 도구가 여기 걸립니다 —
    `toolCredentials`에 그 provider가 없으면 목록에서 빠집니다.
    """
    return [
        spec.build(deps)
        for spec in TOOLS
        if spec.credential is None or spec.credential in credentials
    ]
