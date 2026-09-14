"""보관된 회의 분석 결과 본문을 서버 wire 모양으로 옮깁니다.

현재 관계 enum 이나 모델로 과거 결과를 다시 판정하지 않습니다. 보관 본문은 안쪽 값의 snake_case 이고,
옮긴 dict 는 wire 의 camelCase 입니다.
"""

import json
from typing import Any

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingEvaluationBody,
    MeetingRelationsBody,
    MeetingSummaryBody,
)

__all__ = ["parse_archived_result"]


def parse_archived_result(
    archived: ArchivedRegion,
) -> MeetingRelationsBody | MeetingEvaluationBody | MeetingSummaryBody:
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
            return _relations(value, version)
        if archived.region is AnalysisRegion.SUMMARY:
            return _summary(value)
        return _evaluation(value)
    except (KeyError, TypeError) as error:
        raise ValueError("보관 결과의 필드 형식이 올바르지 않습니다") from error


def _relations(value: dict[str, Any], version: int | None) -> MeetingRelationsBody:
    # 버전 없는 초기 보관분은 관계만 camelCase였고 맥락·평가는 안쪽 형식이었습니다.
    contexts = [dict(item, proposal=_reference(item["proposal"])) for item in value["contexts"]]
    relations = value["relations"]
    if version == 1:
        relations = [
            dict(item, source=_reference(item["source"]), target=_reference(item["target"]))
            for item in relations
        ]
    # 담당·기한과 프로젝트 대비를 싣기 전의 보관분에는 그 목록이 없습니다.
    return MeetingRelationsBody.model_validate(
        {
            "contexts": contexts,
            "relations": relations,
            "assignments": [_assignment(item) for item in value.get("assignments", [])],
            "projectRelations": [
                _project_relation(item) for item in value.get("project_relations", [])
            ],
            "taskChanges": [_task_change(item) for item in value.get("task_changes", [])],
        }
    )


def _assignment(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "proposal": _reference(item["proposal"]),
        "assignee": _assignee(item["assignee"]),
        "assigneeCandidates": [_assignee(candidate) for candidate in item["assignee_candidates"]],
        "due": item["due"],
        "dueCandidates": item["due_candidates"],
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
        "approvedEvidence": item["approved_evidence"],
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
    if "category" in value:
        if value["category"] != "REVIEW":
            raise ValueError("지원하지 않는 보관 참조 종류입니다")
        return {"type": "REVIEW", "itemId": value["id"], "revision": value["revision"]}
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
    # 요약 보관은 첫 버전부터 안쪽 형식이고 참조만 wire 모양으로 옮깁니다.
    converted = _with_wire_references(value)
    converted["clusters"] = converted.pop("clustering")["clusters"]
    return MeetingSummaryBody.model_validate(converted)


def _with_wire_references(value: Any) -> Any:
    """보관 본문 어디에 있든 안쪽 참조({id, revision[, category]})를 wire 참조로 바꿉니다."""
    if isinstance(value, dict):
        if {"id", "revision"} <= set(value) <= {"id", "revision", "category"}:
            return _reference(value)
        return {key: _with_wire_references(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_wire_references(item) for item in value]
    return value


def _evaluation(value: dict[str, Any]) -> MeetingEvaluationBody:
    observations = [
        dict(item, proposals=[_reference(ref) for ref in item["proposals"]])
        for item in value["observations"]
    ]
    return MeetingEvaluationBody.model_validate(dict(value, observations=observations))
