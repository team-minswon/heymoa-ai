"""한국어 기본 문구를 가진 코드가 요구하는 영어 키를 모읍니다."""

from heymoa.application.policies.chat import ProgressLines
from heymoa.application.policies.failures import failure_codes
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
        | {f"code/live/relation_label/{key}" for key in _LIVE_CHECKS}
        | {"code/live/relation_evidence/supports"}
        | {f"code/chat/progress/{key}" for key in ProgressLines.model_fields}
        | {f"code/chat/failure/{code}" for code in failure_codes()}
        | _CHAT_TEXTS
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


# 기동 시 대조할 전체 목록이므로 필수 화면 문구 키를 한 표에 둡니다.
_CHAT_TEXTS = frozenset(
    (
        "code/chat/card/rejected",
        "code/chat/card/github-created",
        "code/chat/card/linear-created",
        "code/chat/card/linear-updated",
        "code/chat/card/overwritten",
        "code/chat/card/batch-refused-item",
        "code/chat/card/batch-count",
        "code/chat/card/batch-refused",
        "code/chat/card/heymoa-done/heymoa_create_note",
        "code/chat/card/heymoa-done/heymoa_update_note",
        "code/chat/card/heymoa-done/heymoa_replace_note_participants",
        "code/chat/card/heymoa-done/heymoa_create_note_guest_participant",
        "code/chat/card/heymoa-done/heymoa_replace_note_guest_participants",
        "code/chat/card/heymoa-done/heymoa_create_review_item",
        "code/chat/card/heymoa-done/heymoa_update_review_item",
        "code/chat/card/heymoa-done/heymoa_batch_update_review_items",
        "code/chat/card/heymoa-done/heymoa_create_task",
        "code/chat/card/heymoa-done/heymoa_update_task",
        "code/chat/card/heymoa-done/heymoa_batch_create_tasks",
        "code/chat/card/heymoa-done/heymoa_batch_update_tasks",
        "code/chat/card/heymoa-done/heymoa_assign_speakers",
        "code/chat/card/heymoa-done/heymoa_assign_speaker_label",
        "code/chat/card/heymoa-done/heymoa_assign_segment_speaker",
        "code/chat/card/heymoa-done/heymoa_mark_notification_read",
        "code/chat/card/heymoa-done/heymoa_send_note_result_mail",
        "code/chat/card/linear-field/assigneeId",
        "code/chat/card/linear-field/priority",
        "code/chat/card/linear-field/labelIds",
        "code/chat/card/linear-field/stateId",
        "code/chat/card/linear-field/dueDate",
        "code/chat/card/linear-field/projectId",
        "code/chat/card/read/workspace.knowledge_relations",
        "code/chat/card/read/workspace.meeting_outgoing_links",
        "code/chat/card/read/workspace.note_agenda",
        "code/chat/card/read/workspace.note_agendas",
        "code/chat/card/read/workspace.note_proposal",
        "code/chat/card/read/workspace.note_proposals",
        "code/chat/card/read/workspace.note_transcript",
        "code/chat/card/read/workspace.project_item",
        "code/chat/card/read/workspace.project_knowledge",
        "code/chat/card/read/workspace.project_meetings",
        "code/chat/card/read/workspace.proposal_relations",
        "code/chat/card/read/workspace.guests",
        "code/chat/card/read/workspace.meeting_review",
        "code/chat/card/read/workspace.members",
        "code/chat/card/read/workspace.note",
        "code/chat/card/read/workspace.note_tidy_status",
        "code/chat/card/read/workspace.projects",
        "code/chat/card/read/workspace.search_tasks",
        "code/chat/card/agenda-search",
        "code/chat/card/body",
        "code/chat/card/deleted-content",
        "code/chat/card/description",
        "code/chat/card/found",
        "code/chat/card/github-create",
        "code/chat/card/github-repos",
        "code/chat/card/github-search",
        "code/chat/card/heymoa-label/assignee",
        "code/chat/card/heymoa-label/assignments",
        "code/chat/card/heymoa-label/audience",
        "code/chat/card/heymoa-label/body",
        "code/chat/card/heymoa-label/changes",
        "code/chat/card/heymoa-label/content",
        "code/chat/card/heymoa-label/displayName",
        "code/chat/card/heymoa-label/due",
        "code/chat/card/heymoa-label/expectedUserIds",
        "code/chat/card/heymoa-label/guestId",
        "code/chat/card/heymoa-label/guestIds",
        "code/chat/card/heymoa-label/included",
        "code/chat/card/heymoa-label/itemId",
        "code/chat/card/heymoa-label/item_id",
        "code/chat/card/heymoa-label/items",
        "code/chat/card/heymoa-label/kind",
        "code/chat/card/heymoa-label/label",
        "code/chat/card/heymoa-label/note_id",
        "code/chat/card/heymoa-label/notification_id",
        "code/chat/card/heymoa-label/participantId",
        "code/chat/card/heymoa-label/projectId",
        "code/chat/card/heymoa-label/project_id",
        "code/chat/card/heymoa-label/segment_id",
        "code/chat/card/heymoa-label/subject",
        "code/chat/card/heymoa-label/task",
        "code/chat/card/heymoa-label/taskId",
        "code/chat/card/heymoa-label/taskStatus",
        "code/chat/card/heymoa-label/task_id",
        "code/chat/card/heymoa-label/title",
        "code/chat/card/heymoa-label/type",
        "code/chat/card/heymoa-label/userId",
        "code/chat/card/heymoa-label/userIds",
        "code/chat/card/heymoa-title/heymoa_assign_segment_speaker",
        "code/chat/card/heymoa-title/heymoa_assign_speaker_label",
        "code/chat/card/heymoa-title/heymoa_assign_speakers",
        "code/chat/card/heymoa-title/heymoa_batch_create_tasks",
        "code/chat/card/heymoa-title/heymoa_batch_update_review_items",
        "code/chat/card/heymoa-title/heymoa_batch_update_tasks",
        "code/chat/card/heymoa-title/heymoa_create_note",
        "code/chat/card/heymoa-title/heymoa_create_note_guest_participant",
        "code/chat/card/heymoa-title/heymoa_create_review_item",
        "code/chat/card/heymoa-title/heymoa_create_task",
        "code/chat/card/heymoa-title/heymoa_mark_notification_read",
        "code/chat/card/heymoa-title/heymoa_replace_note_guest_participants",
        "code/chat/card/heymoa-title/heymoa_replace_note_participants",
        "code/chat/card/heymoa-title/heymoa_send_note_result_mail",
        "code/chat/card/heymoa-title/heymoa_update_note",
        "code/chat/card/heymoa-title/heymoa_update_review_item",
        "code/chat/card/heymoa-title/heymoa_update_task",
        "code/chat/card/heymoa-value/ACTION_ITEM",
        "code/chat/card/heymoa-value/AGENDA",
        "code/chat/card/heymoa-value/CANCELLED",
        "code/chat/card/heymoa-value/COMPLETED",
        "code/chat/card/heymoa-value/DECISION",
        "code/chat/card/heymoa-value/INSIGHT",
        "code/chat/card/heymoa-value/ISSUE",
        "code/chat/card/heymoa-value/NOTE_PARTICIPANTS",
        "code/chat/card/heymoa-value/OPEN",
        "code/chat/card/heymoa-value/QUESTION",
        "code/chat/card/heymoa-value/STATUS_REPORT",
        "code/chat/card/heymoa-value/USERS",
        "code/chat/card/heymoa-warning/heymoa_replace_note_guest_participants",
        "code/chat/card/heymoa-warning/heymoa_replace_note_participants",
        "code/chat/card/heymoa-warning/heymoa_send_note_result_mail",
        "code/chat/card/item-count",
        "code/chat/card/linear-create",
        "code/chat/card/linear-options",
        "code/chat/card/linear-search",
        "code/chat/card/linear-teams",
        "code/chat/card/linear-update",
        "code/chat/card/missed",
        "code/chat/card/no",
        "code/chat/card/none",
        "code/chat/card/plan",
        "code/chat/card/plan-count",
        "code/chat/card/priority/0",
        "code/chat/card/priority/1",
        "code/chat/card/priority/2",
        "code/chat/card/priority/3",
        "code/chat/card/priority/4",
        "code/chat/card/read-summary",
        "code/chat/card/recipients",
        "code/chat/card/repository",
        "code/chat/card/roster/guestIds",
        "code/chat/card/roster/userIds",
        "code/chat/card/speaker",
        "code/chat/card/specified",
        "code/chat/card/summary-history",
        "code/chat/card/summary-history-unnamed",
        "code/chat/card/summary-search",
        "code/chat/card/team",
        "code/chat/card/tool-failed",
        "code/chat/card/transcript-hop",
        "code/chat/card/transcript-search",
        "code/chat/card/truncated",
        "code/chat/card/unknown-label",
        "code/chat/card/unnamed",
        "code/chat/card/unreadable",
        "code/chat/card/untitled",
        "code/chat/card/web-search",
        "code/chat/card/yes",
        "code/chat/failure/no_answer",
        "code/chat/failure/temporary",
        "code/chat/failure/too_long",
        "code/chat/kind/D",
        "code/chat/kind/E",
        "code/chat/kind/K",
        "code/chat/kind/N",
        "code/chat/kind/P",
        "code/chat/kind/R",
        "code/chat/plan/status/blocked",
        "code/chat/plan/status/done",
        "code/chat/plan/status/failed",
        "code/chat/plan/status/pending",
        "code/chat/plan/unavailable",
    )
)
