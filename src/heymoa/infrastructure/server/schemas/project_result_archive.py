import json
from typing import Any

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.run import ArchivedProjectResult
from heymoa.infrastructure.server.schemas.project_results import (
    ProjectComparisonBody,
    ProjectLinksBody,
    ProjectSummaryBody,
)

__all__ = ["parse_archived_result"]


def parse_archived_result(
    purpose: ProjectPurpose,
    archived: ArchivedProjectResult,
) -> ProjectComparisonBody | ProjectSummaryBody | ProjectLinksBody:
    """보관 형식을 옮기며 현재 관계 어휘로 과거 결과를 재판정하지 않습니다."""
    if archived.body is None:
        raise ValueError("성공 결과의 보관 본문이 없습니다")
    value = json.loads(archived.body)
    if not isinstance(value, dict):
        raise ValueError("프로젝트 보관 결과가 객체가 아닙니다")
    version = value.pop("format_version", None)
    if type(version) is not int or version != 1:
        raise ValueError("지원하지 않는 프로젝트 보관 버전입니다")
    try:
        if purpose is ProjectPurpose.COMPARISON:
            return _comparison(value)
        if purpose is ProjectPurpose.CROSS_PROJECT_LINKS:
            return _links(value)
        return _summary(value)
    except (KeyError, TypeError) as error:
        raise ValueError("보관 결과의 필드 형식이 올바르지 않습니다") from error


def _reference(value: dict[str, Any]) -> dict[str, Any]:
    return {"type": value["category"], "itemId": value["id"], "revision": value["revision"]}


def _support(value: dict[str, Any]) -> dict[str, Any]:
    return dict(value, item=_reference(value["item"]))


def _text_changes(value: dict[str, Any]) -> dict[str, Any]:
    changes = {}
    for key in ("assignee", "due"):
        item = value[key]
        if item is not None:
            if set(item) != {"value"}:
                raise ValueError("보관된 원문 변경의 형식이 올바르지 않습니다")
            changes[f"{key}_text"] = item["value"]
    return changes


def _update(value: dict[str, Any]) -> dict[str, Any]:
    changes = {key: value[key] for key in ("current", "task_status") if value[key] is not None}
    if value["content"] is not None:
        if set(value["content"]) != {"value"}:
            raise ValueError("보관된 내용 변경의 형식이 올바르지 않습니다")
        changes["content"] = value["content"]["value"]
    return {
        "target": _reference(value["target"]),
        "support": [_support(item) for item in value["support"]],
        **changes,
        **_text_changes(value),
    }


def _comparison(value: dict[str, Any]) -> ProjectComparisonBody:
    return ProjectComparisonBody.model_validate(
        {
            **value,
            "relations": [
                dict(item, source=_reference(item["source"]), target=_reference(item["target"]))
                for item in value["relations"]
            ],
            "updates": [_update(item) for item in value["updates"]],
            "additions": [
                {"source": _support(item["source"]), **_text_changes(item)}
                for item in value["additions"]
            ],
            "unresolved": [
                dict(item, item=_reference(item["item"])) for item in value["unresolved"]
            ],
        }
    )


def _source(value: dict[str, Any]) -> dict[str, Any]:
    if "item" in value:
        return {
            "type": "APPROVED",
            "item": _reference(value["item"]),
            "evidence": value["evidence"],
        }
    return {"type": "DESCRIPTION", **value}


def _summary(value: dict[str, Any]) -> ProjectSummaryBody:
    return ProjectSummaryBody.model_validate(
        dict(
            value,
            statements=[
                dict(item, sources=[_source(source) for source in item["sources"]])
                for item in value["statements"]
            ],
        )
    )


def _basis(value: dict[str, Any]) -> dict[str, Any]:
    return {"project_id": value["project_id"], "items": [_reference(i) for i in value["items"]]}


def _links(value: dict[str, Any]) -> ProjectLinksBody:
    return ProjectLinksBody.model_validate(
        dict(
            value,
            links=[
                dict(item, source=_basis(item["source"]), target=_basis(item["target"]))
                for item in value["links"]
            ],
            proposals=[
                dict(item, basis=[_basis(basis) for basis in item["basis"]])
                for item in value["proposals"]
            ],
        )
    )
