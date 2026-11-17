"""도구 호출 하나를 가리키는 지문입니다."""

import json
from typing import Any

__all__ = ["fingerprint"]


def fingerprint(name: str | None, args: Any) -> str:
    """이름과 인자로 지문 문자열을 만듭니다. 인자의 키 순서는 무시하고, 직렬화가 안 되는 인자는 문자열로 적습니다."""
    return f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
