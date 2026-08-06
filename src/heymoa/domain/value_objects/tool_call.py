"""도구 호출 하나를 가리키는 지문입니다.

"같은 조회를 또 했나"를 묻는 자리가 셋입니다. provider 루프의 중단 판정, 직결 도구의
반복 차단, 지표의 `tool_repeats`입니다. 셋이 각자 규칙을 가지면 루프가 막은 것과 로그가
센 것이 달라지고, 그때 어느 쪽을 믿을지 정할 근거가 없습니다.
"""

import json
from typing import Any

__all__ = ["fingerprint"]


def fingerprint(name: str | None, args: Any) -> str:
    """이름과 인자를 합친 문자열입니다. 인자의 키 순서는 무시합니다.

    직렬화가 안 되는 인자는 문자열로 적습니다. 계측과 차단이 인자 때문에 터지면
    그 턴을 통째로 죽입니다.
    """
    return f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
