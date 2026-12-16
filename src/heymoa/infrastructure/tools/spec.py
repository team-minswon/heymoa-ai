"""도구 하나의 선언입니다. provider 모듈이 `SPECS` 로 내놓고 카탈로그가 모읍니다."""

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from langchain_core.tools import BaseTool

from heymoa.application.dto.turn_events import ToolTarget

if TYPE_CHECKING:
    from heymoa.application.services.chat.chat_references import ChatReferences
    from heymoa.infrastructure.tools.catalog import ToolDeps
    from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["MODEL_NAME_PATTERN", "ToolSpec", "to_one_line"]

MODEL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
"""모델에게 보이는 도구 이름의 허용 형태입니다."""


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    """계약 이름입니다(`linear.create_issue`). SSE 사건에 이 값이 나갑니다."""

    bundle: str
    """묶음 이름입니다(`linear.issues`). intent 와 profile 의 `tools:` 가 이 단위로 고릅니다."""

    kind: Literal["read", "write"]
    """`write`면 실행 전에 승인 게이트를 지납니다."""

    credential: str | None
    """`toolCredentials`의 키입니다. 없으면 연동 없이 쓰는 내부 도구입니다."""

    build: Callable[["ToolDeps"], BaseTool]

    max_chars: int
    """결과의 글자 수 상한입니다."""

    summarize: Callable[[Mapping[str, Any]], str] | None = None
    """카드 한 줄을 만듭니다. 받는 인자는 검증 전 JSON 이라 어떤 값이 와도 문자열을 돌려줘야 합니다."""

    card: Callable[[Mapping[str, Any]], Mapping[str, Any] | None] | None = None
    """쓰기 도구의 승인 카드 구조를 만듭니다. 값은 사람이 읽는 이름이고 id 를 싣지 않습니다. 없으면 카드는 `summary` 한 줄로 묻습니다."""

    describe: Callable[[Mapping[str, Any], "ChatReferences"], str] | None = None
    """번호표를 보고 카드 한 줄을 만듭니다. 있으면 `summarize` 대신 씁니다."""

    target: Callable[[Mapping[str, Any], "ChatReferences"], ToolTarget | None] = (
        lambda _args, _references: None
    )
    """카드가 가리키는 대상을 번호표로 찾습니다. 어떤 값이 와도 예외를 내지 않습니다."""

    prepare: Callable[[Mapping[str, Any], "ToolDeps", "AgentContext"], Awaitable[Any]] | None = None
    """승인 카드를 내기 전에 바뀌기 전 값을 읽습니다. 카드와 실행이 같은 값을 씁니다.

    Returns:
        못 읽으면 `None` 이고, 그 쓰기는 도구 오류로 끝납니다.
    """

    names: (
        Callable[[Mapping[str, Any], Any, "ToolDeps", "AgentContext"], Awaitable[dict[str, str]]]
        | None
    ) = None
    """승인 카드를 내기 전에 대상 id 의 이름을 읽습니다. 못 읽은 이름은 빠지고 쓰기는 막지 않습니다."""

    step_line: bool = True
    """호출이 화면의 단계 줄(`tool_call_start`·`tool_call_result`)로 서는지입니다. 끄면 `summarize`·`target` 도 쓰지 않습니다."""

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다."""
        return self.name.replace(".", "_")


TITLE_CHARS = 60
"""카드에 싣는 제목의 글자 수입니다."""


def to_one_line(value: Any) -> str:
    """어떤 값이 와도 카드 한 줄에 들어가는 문자열로 만듭니다."""
    return " ".join(str(value).split())[:TITLE_CHARS] if value else ""
