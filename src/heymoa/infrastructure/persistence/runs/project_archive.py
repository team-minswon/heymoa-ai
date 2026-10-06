import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectFailureDto,
    ProjectSuccessDto,
)
from heymoa.application.dto.project_analysis.run import ArchivedProjectResultDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.persistence.runs.archive import to_archive_json

__all__ = [
    "snapshot_job",
    "input_version",
    "archive_result",
    "encode_result",
    "decode_result",
    "snapshot_project_id",
]


def input_version(inputs: ProjectInputDto) -> str:
    return sha256(to_archive_json(_input_body(inputs))).hexdigest()


def _input_body(inputs: ProjectInputDto) -> dict[str, Any]:
    body = asdict(inputs)
    # APP-922 에서 뺀 칸을 옛 요청이 늘 보내던 값으로 채워 접수 중인 실행의 digest·snapshot 을 지킵니다.
    body["project"].update(complete=True, consistent=True)
    return body


def snapshot_job(job: ProjectAnalysisJobDto) -> bytes:
    request = job.request
    # token은 현재 요청의 신뢰 출처 정책에서 받고 보관하지 않습니다.
    return to_archive_json(
        {
            "format_version": 1,
            "inputs": _input_body(request.inputs),
            "input_version": job.input_version,
            "purpose": request.purpose,
            "callback_url": request.callback.url,
        }
    )


def archive_result(outcome: ProjectSuccessDto | ProjectFailureDto) -> ArchivedProjectResultDto:
    if isinstance(outcome, ProjectFailureDto):
        return ArchivedProjectResultDto(None, None, outcome)
    return ArchivedProjectResultDto(
        outcome.version, to_archive_json({"format_version": 1, **asdict(outcome.result)}), None
    )


def encode_result(result: ArchivedProjectResultDto) -> dict[str, Any]:
    return {
        "version": str(result.version) if result.version else None,
        "body": result.body.decode() if result.body is not None else None,
        "digest": sha256(result.body).hexdigest() if result.body is not None else None,
        "failure": asdict(result.failure) if result.failure is not None else None,
    }


def decode_result(value: dict[str, Any]) -> ArchivedProjectResultDto:
    body = value["body"].encode() if value["body"] is not None else None
    if value["digest"] != (sha256(body).hexdigest() if body is not None else None):
        raise ValueError("프로젝트 보관 결과의 무결성 검증에 실패했습니다")
    return ArchivedProjectResultDto(
        parse_tsid(value["version"]) if value["version"] else None,
        body,
        ProjectFailureDto(**value["failure"]) if value["failure"] is not None else None,
    )


def snapshot_project_id(snapshot: bytes) -> Tsid:
    value = json.loads(snapshot)
    if value["format_version"] != 1:
        raise ValueError("지원하지 않는 프로젝트 입력 보관 버전입니다")
    return parse_tsid(value["inputs"]["project"]["project_id"])
