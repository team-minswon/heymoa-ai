from enum import StrEnum

__all__ = ["MeetingRelationKind", "RelationJudgment"]


class MeetingRelationKind(StrEnum):
    """회의 명제 사이 관계의 종류입니다. 끝점 규칙은 `relations.yml` 에 있습니다."""

    SUPPORTS = "SUPPORTS"
    CHALLENGES = "CHALLENGES"
    EXPLAINS = "EXPLAINS"
    ADDRESSES = "ADDRESSES"
    IMPLEMENTS = "IMPLEMENTS"
    DETAILS = "DETAILS"
    UPDATES = "UPDATES"


class RelationJudgment(StrEnum):
    PROPOSED = "PROPOSED"
    UNCERTAIN = "UNCERTAIN"
