"""회의 관계 종류의 지금 정의를 읽습니다. 주장 판정이 관계 종류 설명을 렌더할 때 씁니다."""

from functools import cache

from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.relations.meeting_relation import MeetingRelationKind
from heymoa.infrastructure.policies.loading import load_policies

__all__ = ["meeting_rule"]


@cache
def meeting_rule(kind: MeetingRelationKind) -> RelationRule:
    """지금 정의입니다. 이름·버전·끝점은 제품의 `relations.yml` 하나에서 읽습니다."""
    return load_policies().relations.rule(kind.value)
