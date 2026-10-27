"""한국어 기본 문구를 가진 코드가 요구하는 영어 키를 모읍니다."""

from heymoa.application.policies.chat import ProgressLines
from heymoa.domain.value_objects.meeting_link import LinkAnswer, LinkCondition

__all__ = ["code_texts"]


def code_texts() -> frozenset[str]:
    return frozenset(
        {f"code/meeting/schema/AssignmentOutput/{key}" for key in _ASSIGNMENT_TEXTS}
        | {
            f"code/meeting/schema/RelationPairOutput/$defs/RelationPairAnswer/properties/{field.value}/enum/{answer.value}"
            for field in LinkCondition
            for answer in LinkAnswer
        }
        | {
            f"code/meeting/schema/LinkCandidateOutput/$defs/LinkCandidateItemOutput/properties/c/{kind}/없음"
            for kind in ("enum", "const")
        }
        | {
            f"code/meeting/schema/LinkCandidateOutput/$defs/LinkCandidateItemOutput/properties/fate/enum/{name}"
            for name in ("대체", "충돌", "취소", "해결", "이어짐", "새항목")
        }
        | {
            f"code/meeting/schema/AgendaLinkOutput/$defs/AgendaLinkPairOutput/properties/grade/enum/{name}"
            for name in ("바로 앞 단계", "이른 단계", "무관")
        }
        | {f"code/meeting/input/{key}" for key in _MEETING_INPUTS}
        | {f"code/live/check/{key}" for key in _LIVE_CHECKS}
        | {f"code/chat/progress/{key}" for key in ProgressLines.model_fields}
    )


_ASSIGNMENT_TEXTS = (
    "description",
    "$defs/AssigneeOutput/description",
    "$defs/ActionAssignmentOutput/description",
    "$defs/ActionAssignmentOutput/properties/action_item/description",
    "$defs/ActionAssignmentOutput/properties/due/description",
    "$defs/ActionAssignmentOutput/properties/citations/description",
)


# 렌더의 고정 머리와 관계 어휘입니다. 실제 문구는 각 렌더 옆에 남깁니다.
_MEETING_INPUTS = (
    "approved_heading",
    "past_heading",
    "current_heading",
    "evidence",
    "search_candidates",
    "hypothesis",
    "current_proposal",
    "approved_item",
    "past_proposal",
    "candidates",
    "agenda_pool",
    "agenda_current",
    "chains",
    "agenda_order",
    "date",
    "title",
    "conclusion",
    "open_question",
    "pair_hypothesis",
    "earlier_item",
    "later_proposal",
    "origin_approved",
    "origin_current",
    "started",
    "origin_past",
    "fate/SUPERSEDES",
    "fate/CONFLICTS_WITH",
    "fate/CANCELS",
    "fate/RESOLVES",
    "fate/SUCCEEDS",
    "fate/NEW",
)
_LIVE_CHECKS = (
    "supports",
    "challenges",
    "explains",
    "addresses",
    "implements",
    "details",
    "updates",
)
