import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectPurpose,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.links import CrossProjectLinks
from heymoa.application.dto.project_analysis.run import ArchivedProjectResult
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = [
    "snapshot_job",
    "input_version",
    "archive_result",
    "encode_result",
    "decode_result",
    "snapshot_references",
]


def _json(value: Any) -> bytes:
    return json.dumps(
        value, default=_identifier, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _identifier(value: Any) -> str:
    if isinstance(value, Tsid):
        return str(value)
    raise TypeError("프로젝트 보관 형식으로 변환할 수 없는 값입니다")


def input_version(inputs: ProjectInput) -> str:
    return sha256(_json(_inputs(inputs))).hexdigest()


def _inputs(inputs: ProjectInput) -> dict[str, Any]:
    """보관 형식입니다. **관련 프로젝트가 없으면 그 칸을 안 적습니다.**

    적으면 같은 입력의 버전 해시와 스냅숏 바이트가 배포 전후로 달라져, 배포 사이에 걸친
    같은 요청이 「입력이 다르다」 는 충돌로 끝납니다.
    """
    value = asdict(inputs)
    if not inputs.related:
        del value["related"]
    return value


def snapshot_job(job: ProjectAnalysisJob) -> bytes:
    request = job.request
    # token은 현재 요청의 신뢰 출처 정책에서 받고 보관하지 않습니다.
    return _json(
        {
            "format_version": 1,
            "inputs": _inputs(request.inputs),
            "input_version": job.input_version,
            "purpose": request.purpose,
            "callback_url": request.callback.url,
            "previous_run_id": request.previous_run_id,
        }
    )


def archive_result(
    purpose: ProjectPurpose, outcome: ProjectSuccess | ProjectFailure
) -> ArchivedProjectResult:
    if isinstance(outcome, ProjectFailure):
        return ArchivedProjectResult(None, None, outcome)
    if not isinstance(outcome.result, _RESULT_TYPES[purpose]):
        raise ValueError("요청 목적과 보관 결과의 종류가 다릅니다")
    return ArchivedProjectResult(
        outcome.version, _json({"format_version": 1, **asdict(outcome.result)}), None
    )


_RESULT_TYPES: dict[
    ProjectPurpose, type[ProjectComparison | ProjectSummary | CrossProjectLinks]
] = {
    ProjectPurpose.COMPARISON: ProjectComparison,
    ProjectPurpose.CONCEPT_SUMMARY: ProjectSummary,
    ProjectPurpose.CROSS_PROJECT_LINKS: CrossProjectLinks,
}


def encode_result(result: ArchivedProjectResult) -> dict[str, Any]:
    return {
        "version": str(result.version) if result.version else None,
        "body": result.body.decode() if result.body is not None else None,
        "digest": sha256(result.body).hexdigest() if result.body is not None else None,
        "failure": asdict(result.failure) if result.failure is not None else None,
    }


def decode_result(value: dict[str, Any]) -> ArchivedProjectResult:
    body = value["body"].encode() if value["body"] is not None else None
    if value["digest"] != (sha256(body).hexdigest() if body is not None else None):
        raise ValueError("프로젝트 보관 결과의 무결성 검증에 실패했습니다")
    return ArchivedProjectResult(
        parse_tsid(value["version"]) if value["version"] else None,
        body,
        ProjectFailure(**value["failure"]) if value["failure"] is not None else None,
    )


def snapshot_references(snapshot: bytes) -> tuple[Tsid, Tsid | None]:
    value = json.loads(snapshot)
    if value["format_version"] != 1:
        raise ValueError("지원하지 않는 프로젝트 입력 보관 버전입니다")
    inputs = value["inputs"]
    return (
        parse_tsid(inputs["project"]["project_id"]),
        parse_tsid(inputs["meeting"]["note_id"]) if inputs["meeting"] is not None else None,
    )
