import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.persistence.runs.archive import to_archive_json

__all__ = [
    "archive_region",
    "decode_region",
    "encode_region",
    "snapshot_job",
    "input_version",
    "snapshot_references",
]


def snapshot_job(job: MeetingAnalysisJobDto) -> bytes:
    # token은 호출 시점에 신뢰 출처 정책으로 다시 얻고 보관하지 않습니다.
    return to_archive_json(
        {
            "inputs": _input_body(job.inputs),
            "input_version": job.input_version,
            "requested": sorted(job.requested),
            "callback_url": job.callback.url,
        }
    )


_ADDED_RELATION_LISTS = ("assignments", "project_relations", "task_changes")
"""관계 결과에 나중에 더한 목록입니다. 비었으면 빼서 이미 보관한 본문과 같은 바이트로 둡니다."""


def archive_region(
    region: AnalysisRegion,
    outcome: RegionSuccessDto[RegionResult] | RegionFailureDto,
) -> ArchivedRegionDto:
    if isinstance(outcome, RegionFailureDto):
        return ArchivedRegionDto(region, None, None, outcome)
    result = outcome.result
    if not (
        (region is AnalysisRegion.RELATIONS and isinstance(result, RelationResultDto))
        or (region is AnalysisRegion.SUMMARY and isinstance(result, SummaryResultDto))
    ):
        raise ValueError("보관 영역과 결과 종류가 다릅니다")
    # 내부 보관 형식의 첫 버전입니다. 버전 없는 기존 본문은 읽을 때 그대로 보존합니다.
    body = {"format_version": 1, **asdict(result)}
    if isinstance(result, RelationResultDto):
        for key in _ADDED_RELATION_LISTS:
            if not body[key]:
                del body[key]
    return ArchivedRegionDto(region, outcome.version, to_archive_json(body), None)


def encode_region(region: ArchivedRegionDto) -> dict[str, Any]:
    return {
        "region": region.region.value,
        "version": str(region.version) if region.version else None,
        "body": region.body.decode() if region.body is not None else None,
        "digest": sha256(region.body).hexdigest() if region.body is not None else None,
        "failure": asdict(region.failure) if region.failure is not None else None,
    }


def decode_region(value: dict[str, Any]) -> ArchivedRegionDto:
    body = value["body"].encode() if value["body"] is not None else None
    if value["digest"] != (sha256(body).hexdigest() if body is not None else None):
        raise ValueError("보관 결과의 무결성 검증에 실패했습니다")
    region = AnalysisRegion(value["region"])
    if region is AnalysisRegion.EVALUATION and value["failure"] is None:
        # 평가는 더 만들지 않아 옛 성공 본문도 읽지 않고 퇴역 실패로 돌려줍니다.
        return ArchivedRegionDto(region, None, None, EVALUATION_RETIRED)
    return ArchivedRegionDto(
        region,
        parse_tsid(value["version"]) if value["version"] else None,
        body,
        RegionFailureDto(**value["failure"]) if value["failure"] is not None else None,
    )


def input_version(inputs: MeetingInputDto) -> str:
    """AI가 받은 전체 원본과 읽기 사실의 버전을 계산합니다."""
    return sha256(to_archive_json(_input_body(inputs))).hexdigest()


def _input_body(inputs: MeetingInputDto) -> dict[str, Any]:
    body = asdict(inputs)
    if inputs.read.apply_order_known:
        del body["read"]["apply_order_known"]
    # 출처가 없는 기존 요청은 새 필드 도입 전 digest와 snapshot을 그대로 유지합니다.
    if inputs.read.speaker_source_segment_ids is None:
        del body["read"]["speaker_source_segment_ids"]
    return body


def snapshot_references(snapshot: bytes) -> tuple[Tsid, Tsid]:
    value = json.loads(snapshot)
    return parse_tsid(value["inputs"]["note_id"]), parse_tsid(value["inputs"]["project_id"])
