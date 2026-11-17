"""도구 하나의 선언. provider 모듈이 `SPECS`로 내놓고 카탈로그가 모읍니다."""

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

    max_chars: int
    """결과 상한입니다. 도구 결과는 checkpoint에 남아 이후 턴에 계속 실리므로
    상한이 없으면 긴 조회 하나가 대화를 영원히 무겁게 합니다. 정책이 정합니다."""

    summarize: Callable[[Mapping[str, Any]], str] | None = None
    """카드 한 줄을 만듭니다. **쓰기 도구만이 아니라 조회 도구도 갖습니다.**

    한동안 쓰기 도구 셋만 갖고 있어서 조회 도구는 전부 `summary=null` 로 나갔고, 화면에
    `notes.read` 라는 기계 이름 하나만 떴습니다. "무엇을 보고 있는지"가 안 보이던 이유입니다.

    받는 인자는 모델이 만든 **검증 전** JSON입니다. 타입을 가정하지 말고, 어떤 값이
    와도 문자열을 내야 합니다.
    """

    card: Callable[[Mapping[str, Any]], Mapping[str, Any] | None] | None = None
    """쓰기 도구의 승인 카드 구조입니다(계약 `tool_approval_request.card`). 값은 모두 사람이 읽는 이름이고
    id 를 싣지 않습니다. 받는 인자의 계약은 `summarize` 와 같습니다. 없으면 카드는 `summary` 한 줄로 묻습니다."""

    describe: Callable[[Mapping[str, Any], "ChatReferences"], str] | None = None
    """번호표를 보고 카드 한 줄을 만듭니다. 있으면 `summarize` 대신 씁니다.

    번호(`D3`)만 받는 도구가 「결정 ‘스토어 제출일’ 이력 보기」처럼 무엇을 여는지 말하려면 그 번호에
    실린 내용을 알아야 합니다. 받는 인자의 계약은 `summarize` 와 같습니다."""

    target: Callable[[Mapping[str, Any], "ChatReferences"], ToolTarget | None] = (
        lambda _args, _references: None
    )
    """카드가 가리키는 곳입니다. `summarize` 와 같은 계약(검증 전 JSON, 어떤 값이 와도 안 터짐)에
    이 턴의 번호표가 더해집니다 -- 모델은 번호로 부르고 칩은 id 로 그립니다."""

    prepare: Callable[[Mapping[str, Any], "ToolDeps", "AgentContext"], Awaitable[Any]] | None = None
    """승인 카드를 내기 전에 읽어 둘 값입니다(고치는 쓰기의 바뀌기 전 값). 카드와 실행이 같은 값을 씁니다.

    `None` 을 돌려주면 못 읽은 것이고, 그 쓰기는 카드 없이 도구 오류로 끝납니다."""

    names: (
        Callable[[Mapping[str, Any], Any, "ToolDeps", "AgentContext"], Awaitable[dict[str, str]]]
        | None
    ) = None
    """승인 카드 전에 읽어 둘 대상 id 의 이름입니다(인자, 바뀌기 전 값 → id → 이름). 카드와 결과가 id 대신
    이름을 적습니다. 못 읽은 이름은 빠질 뿐 쓰기를 막지 않습니다."""

    step_line: bool = True
    """호출이 화면의 단계 줄(`tool_call_start`·`tool_call_result`)로 서는지입니다.

    끄는 것은 탐색 agent 에 맡기는 위임뿐입니다. 화면에는 에이전트를 부른 사실보다 그 안의 실제 도구 호출이
    섭니다(APP-848). 끄면 `summarize`·`target` 도 쓰이지 않습니다.
    """

    @property
    def model_name(self) -> str:
        """모델에게 보이는 이름입니다. 점을 밑줄로 바꿉니다."""
        return self.name.replace(".", "_")


TITLE_CHARS = 60
"""카드에 실을 제목 길이입니다. 카드는 한 줄이고 제목은 아직 검증 전입니다."""


def to_one_line(value: Any) -> str:
    """무엇이 와도 카드 한 줄에 들어가는 문자열로 만듭니다.

    모양이 이상한 값도 그대로 보여줍니다. 승인하는 사람에게는 그것도 정보입니다.
    """
    return " ".join(str(value).split())[:TITLE_CHARS] if value else ""
