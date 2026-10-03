import json
from typing import Any

from heymoa.application.dto.project_analysis.run import ArchivedProjectResultDto
from heymoa.infrastructure.server.schemas.project_results import ProjectSummaryBody

__all__ = ["parse_archived_result"]


def parse_archived_result(archived: ArchivedProjectResultDto) -> ProjectSummaryBody:
    """보관 형식을 전달 형식으로 옮기며 과거 결과를 다시 판정하지 않습니다."""
    if archived.body is None:
        raise ValueError("성공 결과의 보관 본문이 없습니다")
    value = json.loads(archived.body)
    if not isinstance(value, dict):
        raise ValueError("프로젝트 보관 결과가 객체가 아닙니다")
    version = value.pop("format_version", None)
    if type(version) is not int or version != 1:
        raise ValueError("지원하지 않는 프로젝트 보관 버전입니다")
    try:
        return _summary(value)
    except (KeyError, TypeError) as error:
        raise ValueError("보관 결과의 필드 형식이 올바르지 않습니다") from error


def _reference(value: dict[str, Any]) -> dict[str, Any]:
    return {"type": value["category"], "itemId": value["id"], "revision": value["revision"]}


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
