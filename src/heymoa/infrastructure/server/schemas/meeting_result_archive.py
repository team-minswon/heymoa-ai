"""보관된 회의 분석 결과 본문을 서버 wire 모양으로 옮깁니다.

현재 관계 enum 이나 모델로 과거 결과를 다시 판정하지 않습니다. 보관 본문은 안쪽 값의 snake_case 이고,
옮긴 dict 는 wire 의 camelCase 입니다.
"""

import json
from typing import Any

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingItemEnrichmentBody,
    MeetingRelationsBody,
    MeetingSummaryBody,
)

__all__ = ["parse_archived_result"]


def parse_archived_result(
    archived: ArchivedRegionDto,
) -> MeetingRelationsBody | MeetingSummaryBody | MeetingItemEnrichmentBody:
    """보관 형식만 옮깁니다. 현재 관계 enum이나 모델로 과거 결과를 다시 판정하지 않습니다."""
    if archived.body is None:
        raise ValueError("성공 결과의 보관 본문이 없습니다")
    value = json.loads(archived.body)
    if not isinstance(value, dict):
        raise ValueError("보관 본문이 객체가 아닙니다")
    has_version = "format_version" in value
    version = value.pop("format_version", None)
    if has_version and (type(version) is not int or version != 1):
        raise ValueError("지원하지 않는 보관 형식입니다")
    try:
        if archived.region is AnalysisRegion.RELATIONS:
            return _relations(value)
        if archived.region is AnalysisRegion.SUMMARY:
            return _summary(value)
        if archived.region is AnalysisRegion.ITEM_ENRICHMENT:
            return MeetingItemEnrichmentBody.model_validate(
                {"assignments": [_assignment(item) for item in value["assignments"]]}
            )
        raise ValueError(f"성공 본문을 보내지 않는 영역입니다: {archived.region.value}")
    except (KeyError, TypeError) as error:
        raise ValueError("보관 결과의 필드 형식이 올바르지 않습니다") from error


def _relations(value: dict[str, Any]) -> MeetingRelationsBody:
    # 옛 보관분의 회의 안 관계·맥락·담당은 보낼 칸이 없어 읽지 않습니다. 프로젝트 대비를 싣기 전의
    # 보관분에는 그 목록이 없습니다.
    return MeetingRelationsBody.model_validate(
        {
            "projectRelations": [
                _project_relation(item) for item in value.get("project_relations", [])
            ],
            "taskChanges": [_task_change(item) for item in value.get("task_changes", [])],
            "meetingLinks": [_meeting_link(item) for item in value.get("meeting_links", [])],
            "agendaLinks": [_agenda_link(item) for item in value.get("agenda_links", [])],
            "conflicts": [_meeting_link(item) for item in value.get("conflicts", [])],
        }
    )


def _meeting_link(item: dict[str, Any]) -> dict[str, Any]:
    target = item["target"]
    return {
        "source": _reference(item["source"]),
        "target": (
            _approved_reference(target)
            if item["target_note_id"] is None
            else {"noteId": item["target_note_id"], **_reference(target)}
        ),
        "kind": item["fate"],
        "evidenceSequences": item["evidence_sequences"],
        "reason": item["reason"],
    }


def _agenda_link(item: dict[str, Any]) -> dict[str, Any]:
    source = (
        {"agendaId": item["source_agenda_id"]}
        if item["source_agenda_id"] is not None
        else {"ref": item["source_ref"]}
    )
    return {
        "source": source,
        "target": {
            "noteId": item["target_note_id"],
            **(
                {"agendaId": item["target_agenda_id"]}
                if item["target_agenda_id"] is not None
                else {"ref": item["target_ref"]}
            ),
        },
    }


def _assignment(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "proposal": _reference(item["proposal"]),
        "assignee": _assignee(item["assignee"]),
        "due": item["due"],
        "citations": item["citations"],
    }


def _project_relation(item: dict[str, Any]) -> dict[str, Any]:
    """도착 종류는 끝낼 표시를 정할 때만 쓰고 wire 에는 싣지 않습니다."""
    return {
        "source": _reference(item["source"]),
        "target": _approved_reference(item["target"]),
        "kind": item["kind"],
        "label": item["label"],
        "definitionVersion": item["definition_version"],
        "judgment": item["judgment"],
        "endsTarget": item["ends_target"],
        "reason": item["reason"],
        "conditions": item["conditions"],
        "citations": item["citations"],
    }


def _task_change(item: dict[str, Any]) -> dict[str, Any]:
    """보관 본문의 null 은 미변경이라 wire 에서 필드를 뺍니다."""
    change: dict[str, Any] = {
        "proposal": _reference(item["proposal"]),
        "target": _approved_reference(item["target"]),
        "reason": item["reason"],
        "citations": item["citations"],
    }
    if item["status"] is not None:
        change["status"] = item["status"]
    if item["assignee"] is not None:
        change["assignee"] = {"value": _assignee(item["assignee"]["value"])}
    if item["due"] is not None:
        change["due"] = {"value": item["due"]["value"]}
    return change


def _reference(value: dict[str, Any]) -> dict[str, Any]:
    return {"proposalId": value["id"], "revision": value["revision"]}


def _approved_reference(value: dict[str, Any]) -> dict[str, Any]:
    return {"type": "APPROVED", "itemId": value["id"], "revision": value["revision"]}


def _assignee(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    if "speaker_id" in value:
        return {"type": "SPEAKER", "speakerId": value["speaker_id"]}
    return {"type": "PARTICIPANT", "participantType": value["kind"], "id": value["id"]}


def _summary(value: dict[str, Any]) -> MeetingSummaryBody:
    # 요약 보관은 안쪽 형식이고 참조만 wire 모양으로 옮깁니다. 옛 모양은 보관을 읽을 때 실패로 바뀝니다.
    sections = [_section(section) for section in value.get("sections", [])]
    links = [_agenda_link(item) for item in value.get("agenda_links", [])]
    return MeetingSummaryBody.model_validate(
        _with_wire_references({**value, "sections": sections, "agenda_links": links})
    )


def _section(value: dict[str, Any]) -> dict[str, Any]:
    """안건의 순번은 보관에만 두고, 소속은 명제 id 목록으로 냅니다. 순서는 server 가 정합니다."""
    section = {k: v for k, v in value.items() if k not in ("ordinal", "members")}
    if section.get("agenda_id") and not section.get("ref"):
        # 늦은 회의 중 쓰기가 이 안건을 지웠어도 server 가 누적 callback 사이에서 같은 id 로 잇습니다(APP-1116)
        section["ref"] = section["agenda_id"]
    return {**section, "proposal_ids": [member["id"] for member in value["members"]]}


def _with_wire_references(value: Any) -> Any:
    """보관 본문 어디에 있든 안쪽 참조({id, revision})를 wire 참조로 바꿉니다."""
    if isinstance(value, dict):
        if set(value) == {"id", "revision"}:
            return _reference(value)
        return {key: _with_wire_references(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_wire_references(item) for item in value]
    return value
