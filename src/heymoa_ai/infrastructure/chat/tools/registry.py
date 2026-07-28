"""도구 레지스트리.

**`providers/`가 무엇이 있는지 정합니다.** 여기는 모아서 이름을 옮기고 자격으로 거를 뿐,
어떤 도구가 있는지 미리 알지 않습니다. 새 연동은 `providers/`에 파일 하나입니다.

`kind`는 승인 게이트가, `credential`은 바인딩 필터가 씁니다.
"""

from collections.abc import Mapping

from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.tools.providers import collect
from heymoa_ai.infrastructure.chat.tools.spec import MODEL_NAME_PATTERN, ToolSpec
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["MODEL_NAME_PATTERN", "TOOLS", "WRITE_TOOLS", "ToolSpec", "contract_name", "tools_for"]

TOOLS: tuple[ToolSpec, ...] = collect()

WRITE_TOOLS: frozenset[str] = frozenset(s.model_name for s in TOOLS if s.kind == "write")
"""**모델이 부르는 이름**이 담깁니다. 게이트가 tool_call의 `name`을 이 집합과 대조합니다.

**실행 노드에서 봅니다** — 바인딩 단계에 걸면 모델이 이름을 지어내 부르는 경로로
우회됩니다 (APP-108 리뷰). provider가 쓰기 도구를 더하면 여기 자동으로 들어옵니다.
"""

CONTRACT_NAMES: dict[str, str] = {s.model_name: s.name for s in TOOLS}
"""모델이 부르는 이름 → 계약 이름. SSE 이벤트에는 계약 이름이 나갑니다."""


def contract_name(model_name: str) -> str:
    """모르는 이름(모델이 지어낸 것)은 그대로 돌려줍니다."""
    return CONTRACT_NAMES.get(model_name, model_name)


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
