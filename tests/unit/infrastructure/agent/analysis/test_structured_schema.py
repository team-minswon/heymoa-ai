"""구조화 출력 스키마가 provider의 strict 모드를 통과하는 모양인가.

**이 검사가 없어서 프로덕션 분석이 6건 통째로 실패했습니다.** 단위 테스트는 전부 가짜
모델을 쓰는데 그것들은 스키마를 provider에 안 보냅니다. 그래서 스키마가 거절당하는 것은
실제 호출에서만 드러나고, 그 자리는 eval뿐인데 과금이라 매번 안 돕니다.

여기는 스키마 문자열만 봅니다. 공짜이고, 같은 실패를 다시 겪지 않게 하는 유일한 자리입니다.
"""

from typing import Any

from heymoa.infrastructure.agent.analysis.section import section_schema
from tests.factories.policies import limits


def _objects(node: Any) -> list[dict[str, Any]]:
    """스키마 안의 object를 전부 모읍니다. 중첩된 것 하나만 빠져도 400입니다."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_objects(value))
    return found


def test_모든_object가_추가_속성을_막는다() -> None:
    """provider의 strict 모드가 `additionalProperties: false`를 요구합니다.

    pydantic은 `extra="forbid"`가 있을 때만 이것을 냅니다. 빠지면 모델을 부르는 순간
    400이고, 섹션 셋이 다 같은 스키마를 쓰므로 분석이 통째로 실패합니다.
    """
    objects = _objects(section_schema(limits()).model_json_schema())

    assert objects and all(o.get("additionalProperties") is False for o in objects)
