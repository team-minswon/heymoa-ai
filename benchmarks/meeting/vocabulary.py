"""회의 관계 종류를 기록에서 읽는 규칙입니다. 옛 이름은 APP-601 이전표로 바꿔 읽습니다.

회의 관계는 실시간 관계 어휘(`relations.yml`)로 옮겼습니다. 그 전의 기록과 합성 기대값은 옛 이름을 그대로
갖고 있어, 읽을 때만 새 이름으로 바꿉니다. 방향이 뒤집힌 둘(`EXECUTES`·`RESPONDS_TO`)은 끝점도 뒤집어 읽습니다.
이 표가 바꿔 읽기의 유일한 자리입니다(docs `spec/APP-601` "단일 어휘" 표).
"""

from functools import cache

from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.infrastructure.policies.loading import load_policies

__all__ = ["meeting_rule", "read_kind"]

_LEGACY: dict[str, tuple[MeetingRelationKind, bool]] = {
    "SUPPORTS_DECISION": (MeetingRelationKind.SUPPORTS, False),
    "REPORTS_PROGRESS": (MeetingRelationKind.UPDATES, False),
    "EXECUTES": (MeetingRelationKind.IMPLEMENTS, True),
    "RESOLVES": (MeetingRelationKind.ADDRESSES, False),
    "RESPONDS_TO": (MeetingRelationKind.ADDRESSES, True),
    "BACKGROUND": (MeetingRelationKind.SUPPORTS, False),
}
"""옛 이름 → (새 종류, 끝점을 뒤집어 읽는가)입니다."""


def read_kind(name: str) -> tuple[MeetingRelationKind, bool]:
    """기록의 종류 이름을 지금 종류로 읽습니다. 옛 이름이면 끝점을 뒤집어 읽을지도 함께 냅니다.

    Raises:
        ValueError: 옛 이름도 지금 이름도 아닐 때.
    """
    if name in _LEGACY:
        return _LEGACY[name]
    return MeetingRelationKind(name), False


@cache
def meeting_rule(kind: MeetingRelationKind) -> RelationRule:
    """지금 정의입니다. 이름·버전·끝점은 제품의 `relations.yml` 하나에서 읽습니다."""
    return load_policies().relations.rule(kind.value)
