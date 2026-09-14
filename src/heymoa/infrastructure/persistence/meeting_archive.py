import json
from dataclasses import asdict
from datetime import date
from hashlib import sha256
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob, RetainedRegion
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionResult,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion
from heymoa.application.dto.meeting_analysis.summary import SummaryResult
from heymoa.application.identifiers.tsid import Tsid, parse_tsid

__all__ = [
    "archive_region",
    "decode_region",
    "encode_region",
    "snapshot_job",
    "input_version",
    "snapshot_references",
]


def _json(value: Any) -> bytes:
    return json.dumps(
        value, default=_identifier, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _identifier(value: Any) -> str:
    if isinstance(value, Tsid):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("보관 형식으로 변환할 수 없는 값입니다")


def snapshot_job(job: MeetingAnalysisJob) -> bytes:
    # token은 호출 시점에 신뢰 출처 정책으로 다시 얻고 보관하지 않습니다.
    return _json(
        {
            "inputs": _input_body(job.inputs),
            "input_version": job.input_version,
            "requested": sorted(job.requested),
            "callback_url": job.callback.url,
            "previous_run_id": job.previous_run_id,
            **({"retained": [asdict(item) for item in job.retained]} if job.retained else {}),
        }
    )


_ADDED_RELATION_LISTS = ("assignments", "project_relations", "task_changes")
"""관계 결과에 나중에 더한 목록입니다. 비었으면 빼서 이미 보관한 본문과 같은 바이트로 둡니다."""


def archive_region(
    region: AnalysisRegion,
    outcome: RegionSuccess[RegionResult] | RegionFailure,
) -> ArchivedRegion:
    if isinstance(outcome, RegionFailure):
        return ArchivedRegion(region, None, None, outcome)
    result = outcome.result
    if not (
        (region is AnalysisRegion.RELATIONS and isinstance(result, RelationResult))
        or (region is AnalysisRegion.EVALUATION and isinstance(result, EvaluationResult))
        or (region is AnalysisRegion.SUMMARY and isinstance(result, SummaryResult))
    ):
        raise ValueError("보관 영역과 결과 종류가 다릅니다")
    # 내부 보관 형식의 첫 버전입니다. 버전 없는 기존 본문은 읽을 때 그대로 보존합니다.
    body = {"format_version": 1, **asdict(result)}
    if isinstance(result, RelationResult):
        for key in _ADDED_RELATION_LISTS:
            if not body[key]:
                del body[key]
    return ArchivedRegion(region, outcome.version, _json(body), None)


def encode_region(region: ArchivedRegion) -> dict[str, Any]:
    return {
        "region": region.region.value,
        "version": str(region.version) if region.version else None,
        "body": region.body.decode() if region.body is not None else None,
        "digest": sha256(region.body).hexdigest() if region.body is not None else None,
        "failure": asdict(region.failure) if region.failure is not None else None,
    }


def decode_region(value: dict[str, Any]) -> ArchivedRegion:
    body = value["body"].encode() if value["body"] is not None else None
    if value["digest"] != (sha256(body).hexdigest() if body is not None else None):
        raise ValueError("보관 결과의 무결성 검증에 실패했습니다")
    return ArchivedRegion(
        AnalysisRegion(value["region"]),
        parse_tsid(value["version"]) if value["version"] else None,
        body,
        RegionFailure(**value["failure"]) if value["failure"] is not None else None,
    )


def input_version(inputs: MeetingInput) -> str:
    """AI가 받은 전체 원본과 읽기 사실의 버전을 계산합니다."""
    return sha256(_json(_input_body(inputs))).hexdigest()


def _input_body(inputs: MeetingInput) -> dict[str, Any]:
    body = asdict(inputs)
    if inputs.review is None:
        del body["review"]
    if inputs.read.apply_order_known:
        del body["read"]["apply_order_known"]
    # 출처가 없는 기존 요청은 새 필드 도입 전 digest와 snapshot을 그대로 유지합니다.
    if inputs.read.speaker_source_segment_ids is None:
        del body["read"]["speaker_source_segment_ids"]
    return body


def snapshot_references(snapshot: bytes) -> tuple[Tsid, Tsid, tuple[RetainedRegion, ...]]:
    value = json.loads(snapshot)
    return (
        parse_tsid(value["inputs"]["note_id"]),
        parse_tsid(value["inputs"]["project_id"]),
        tuple(
            RetainedRegion(
                AnalysisRegion(item["region"]),
                parse_tsid(item["run_id"]),
                parse_tsid(item["version"]),
            )
            for item in value.get("retained", [])
        ),
    )
