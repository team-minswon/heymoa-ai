from enum import StrEnum

__all__ = ["MeetingRelationKind", "RelationJudgment"]


# 방향과 판단 상태는 같은 관계 제안의 어휘이므로 함께 둡니다.
class MeetingRelationKind(StrEnum):
    """회의 명제 사이 관계의 종류입니다. 실시간 원장과 같은 어휘이고 끝점 규칙은 `relations.yml` 이 갖습니다."""

    SUPPORTS = "SUPPORTS"
    CHALLENGES = "CHALLENGES"
    EXPLAINS = "EXPLAINS"
    ADDRESSES = "ADDRESSES"
    IMPLEMENTS = "IMPLEMENTS"
    DETAILS = "DETAILS"
    BELONGS_TO = "BELONGS_TO"
    UPDATES = "UPDATES"


class RelationJudgment(StrEnum):
    PROPOSED = "PROPOSED"
    UNCERTAIN = "UNCERTAIN"
