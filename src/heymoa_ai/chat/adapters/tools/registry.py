"""도구 레지스트리.

**`providers/`가 무엇이 있는지 정합니다.** 여기는 모아서 이름을 옮기고 자격으로 거를 뿐,
어떤 도구가 있는지 미리 알지 않습니다. 새 연동은 `providers/`에 파일 하나입니다.

`kind`는 승인 게이트가, `credential`은 바인딩 필터가 씁니다.
"""

from collections.abc import Mapping

from langchain_core.tools import BaseTool

from heymoa_ai.chat.adapters.tools.providers import collect
from heymoa_ai.chat.adapters.tools.spec import MODEL_NAME_PATTERN, ToolSpec
from heymoa_ai.chat.adapters.tools.types import ChatDeps

__all__ = [
    "EXTERNAL_PROVIDERS",
    "MODEL_NAME_PATTERN",
    "PROVIDERS",
    "TOOLS",
    "WRITE_TOOLS",
    "ToolSpec",
    "clamp",
    "contract_name",
    "tools_for",
]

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


PROVIDERS: frozenset[str] = frozenset(spec.provider for spec in TOOLS)
"""쓸 수 있는 provider 이름입니다. profile이 이 중에서 고릅니다."""

EXTERNAL_PROVIDERS: frozenset[str] = frozenset(
    spec.provider for spec in TOOLS if spec.credential is not None
)
"""**유저 자격이 필요한 provider입니다** — 곧 우리 밖의 서비스입니다.

`credential`이 있는지로 가릅니다. 이름을 손으로 나열하면 다음 연동(notion 등)이 조용히
빠집니다. 내부 도구(`notes`·`transcripts`)는 자격이 없어서 자동으로 제외됩니다.
"""

LIMITS: dict[str, int] = {spec.model_name: spec.max_chars for spec in TOOLS}

TRUNCATED = "\n\n(결과가 길어 앞부분만 실었습니다)"


def clamp(model_name: str, text: str) -> str:
    """도구 결과를 그 도구의 상한까지 줄입니다. **행 단위로 자릅니다.**

    글자 수로 자르면 `- App (APP) · id: abc123` 같은 행이 반토막 나서 모델이 다음
    도구 호출에 쓸 id를 잃습니다. 모르는 이름(모델이 지어낸 것)은 안 자릅니다 —
    그건 실행되지 않아서 결과가 없습니다.
    """
    limit = LIMITS.get(model_name)
    if limit is None or len(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        if used + len(line) + 1 <= limit:
            kept.append(line)
            used += len(line) + 1
            continue
        # **한 행이 통째로 상한을 넘는 경우입니다.** 줄바꿈 없는 전사가 그렇습니다.
        # 여기서 멈추기만 하면 결과가 통째로 사라져서 도구를 부른 의미가 없어집니다.
        # 그때만 글자 수로 자릅니다.
        if not kept:
            kept.append(line[:limit])
        break
    return "\n".join(kept) + TRUNCATED


def tools_for(
    deps: ChatDeps, credentials: Mapping[str, str], providers: frozenset[str]
) -> list[BaseTool]:
    """**연동 안 됐거나 이 대화가 안 쓰는 도구는 모델에게 아예 안 보입니다.**

    둘을 함께 봅니다. `providers`는 profile이 정한 범위이고 `credentials`는 유저가
    실제로 연동한 것입니다. 자격만 보면 Linear를 연동한 순간 모든 대화가 Linear
    도구 전부를 보고, 범위만 보면 연동 안 된 도구를 부르고 실패합니다.
    """
    return [
        spec.build(deps)
        for spec in TOOLS
        if spec.provider in providers
        and (spec.credential is None or spec.credential in credentials)
    ]
