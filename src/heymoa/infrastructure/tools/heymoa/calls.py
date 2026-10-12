"""쓰기 호출 하나가 state 에서 읽는 두 값입니다. 그래프가 쓰고 도구가 읽어서 키를 여기 둡니다."""

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Final

from langchain.tools import ToolRuntime

__all__ = [
    "APPROVAL_IDS",
    "ARGS_DIGEST",
    "CARD_DIGEST",
    "BEFORES",
    "NAMES",
    "approval_id_of",
    "args_digest",
    "befores_of",
    "names_of",
]

APPROVAL_IDS: Final = "provider_approval_ids"
"""`tool_call_id` → 사람이 답한 승인 카드의 id 입니다. 승인 노드가 재개 값에서 씁니다."""

BEFORES: Final = "provider_befores"
"""`tool_call_id` → 카드를 내기 전에 server 에서 읽은 바뀌기 전 값입니다. 일괄 쓰기는 항목마다 하나씩입니다."""


NAMES: Final = "provider_names"
"""`tool_call_id` → 카드 전에 읽은 대상 id 의 이름입니다. 카드와 쓰기 결과가 id 대신 이름을 적습니다."""


ARGS_DIGEST: Final = "#args"
"""이름 표에 같이 두는, 카드를 만든 인자의 지문입니다. id 는 `#` 로 시작하지 않아 섞이지 않습니다.
실행 때 인자의 지문이 이것과 다르면 카드에 보인 것과 다른 요청이라 보내지 않습니다."""


CARD_DIGEST: Final = "#card"
"""이름 표에 같이 두는, 사람이 본 승인 카드의 지문입니다. 실행 때 같은 요청에서 다시 만든 카드가 이것과
다르면(이름·바뀌기 전 값이 바뀌었으면) 사람이 승인한 것과 다른 쓰기라 보내지 않습니다."""


def args_digest(values: Mapping[str, Any]) -> str:
    """검증한 인자의 지문입니다. 카드를 만들 때와 실행할 때 같은 모양(`model_dump`)을 넣습니다."""
    text = json.dumps(values, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def approval_id_of(runtime: ToolRuntime[Any]) -> str:
    return str(_by_call(runtime, APPROVAL_IDS) or "")


def befores_of(runtime: ToolRuntime[Any]) -> Any:
    return _by_call(runtime, BEFORES)


def names_of(runtime: ToolRuntime[Any]) -> dict[str, str]:
    names = _by_call(runtime, NAMES)
    return dict(names) if isinstance(names, Mapping) else {}


def _by_call(runtime: ToolRuntime[Any], key: str) -> Any:
    state = runtime.state if isinstance(runtime.state, Mapping) else {}
    values = state.get(key)
    return values.get(str(runtime.tool_call_id)) if isinstance(values, Mapping) else None
