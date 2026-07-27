"""도구 레지스트리.

**`ToolSpec`이 경계입니다.** 새 도구를 더할 때 고칠 곳은 `TOOLS` 목록 한 줄이고,
MCP를 붙이게 되면 "`ToolSpec`을 만드는 어댑터" 구현 하나로 들어옵니다.

`kind`는 승인 게이트가, `credential`은 바인딩 필터가 씁니다. APP-108에서 값 없이 먼저
그어두고 APP-79에서 채웠습니다 — 나중에 넣었다면 도구 셋을 다시 다 손대야 했습니다.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.tools.external import (
    build_github_create_issue,
    build_github_list_repos,
    build_linear_create_issue,
    build_linear_list_projects,
    build_linear_list_teams,
    build_linear_search_issues,
)
from heymoa_ai.infrastructure.chat.tools.notes import build_notes_list, build_notes_read
from heymoa_ai.infrastructure.chat.tools.search import build_transcripts_search
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["MODEL_NAME_PATTERN", "TOOLS", "WRITE_TOOLS", "ToolSpec", "contract_name", "tools_for"]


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
    """`write`면 APP-79의 승인 게이트가 자동으로 걸립니다."""
    credential: str | None
    """`toolCredentials`의 키입니다. 내부 도구는 `None`입니다."""
    build: Callable[[ChatDeps], BaseTool]
    """**함수인 이유**는 도구가 클라이언트·저장소를 물어야 하는데 `TOOLS`는 모듈 수준
    상수라 그것들을 import 시점에 못 알기 때문입니다."""

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다 — provider가 점을 거절합니다."""
        return self.name.replace(".", "_")


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(name="notes.list", kind="read", credential=None, build=build_notes_list),
    ToolSpec(name="notes.read", kind="read", credential=None, build=build_notes_read),
    ToolSpec(
        name="transcripts.search", kind="read", credential=None, build=build_transcripts_search
    ),
    ToolSpec(
        name="linear.list_teams",
        kind="read",
        credential="linear",
        build=build_linear_list_teams,
    ),
    ToolSpec(
        name="linear.list_projects",
        kind="read",
        credential="linear",
        build=build_linear_list_projects,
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
        name="github.list_repos",
        kind="read",
        credential="github",
        build=build_github_list_repos,
    ),
    ToolSpec(
        name="github.create_issue",
        kind="write",
        credential="github",
        build=build_github_create_issue,
    ),
)

WRITE_TOOLS: frozenset[str] = frozenset(s.model_name for s in TOOLS if s.kind == "write")
"""**모델이 부르는 이름**이 담깁니다. 게이트가 tool_call의 `name`을 이 집합과 대조합니다."""

CONTRACT_NAMES: dict[str, str] = {s.model_name: s.name for s in TOOLS}
"""모델이 부르는 이름 → 계약 이름. SSE 이벤트에는 계약 이름이 나갑니다."""


def contract_name(model_name: str) -> str:
    """모르는 이름(모델이 지어낸 것)은 그대로 돌려줍니다."""
    return CONTRACT_NAMES.get(model_name, model_name)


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
