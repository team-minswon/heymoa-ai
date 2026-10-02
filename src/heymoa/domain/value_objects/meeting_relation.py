from enum import StrEnum

__all__ = ["MeetingRelationKind", "RelationJudgment"]


# 방향과 판단 상태는 같은 관계 제안의 어휘이므로 함께 둡니다.
class MeetingRelationKind(StrEnum):
    """회의 명제 사이 관계의 종류입니다. 실시간 원장과 같은 어휘이고 끝점 규칙은 `relations.yml` 이 갖습니다.

    출발이 자식, 도착이 부모입니다. 회의 결과는 명제마다 부모가 하나인 나무로 보입니다.
    """

    SUPPORTS = "SUPPORTS"
    CHALLENGES = "CHALLENGES"
    EXPLAINS = "EXPLAINS"
    ADDRESSES = "ADDRESSES"
    IMPLEMENTS = "IMPLEMENTS"
    DETAILS = "DETAILS"
    BELONGS_TO = "BELONGS_TO"
    UPDATES = "UPDATES"

    def is_parent(self) -> bool:
        """나무의 부모 관계입니다. 반박은 대상을 받치지 않으므로 나무 밖 곁가지로 붙습니다."""
        return self is not MeetingRelationKind.CHALLENGES


class RelationJudgment(StrEnum):
    PROPOSED = "PROPOSED"
    UNCERTAIN = "UNCERTAIN"
