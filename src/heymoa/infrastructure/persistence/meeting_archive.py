import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.server.schemas.meeting_relation import MeetingRelationBody

__all__ = ["archive_region", "decode_region", "encode_region", "snapshot_job"]


def _json(value: Any) -> bytes:
    return json.dumps(
        value, default=_identifier, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _identifier(value: Any) -> str:
    if isinstance(value, Tsid):
        return str(value)
    raise TypeError("보관 형식으로 변환할 수 없는 값입니다")


def snapshot_job(job: MeetingAnalysisJob) -> bytes:
    # token은 호출 시점에 신뢰 출처 정책으로 다시 얻고 보관하지 않습니다.
    return _json(
        {
            "inputs": asdict(job.inputs),
            "input_version": job.input_version,
            "requested": sorted(job.requested),
            "callback_url": job.callback.url,
            "previous_run_id": job.previous_run_id,
        }
    )


def archive_region(
    region: AnalysisRegion,
    outcome: RegionSuccess[RelationResult | EvaluationResult] | RegionFailure,
) -> ArchivedRegion:
    if isinstance(outcome, RegionFailure):
        return ArchivedRegion(region, None, None, outcome)
    result = outcome.result
    if region is AnalysisRegion.RELATIONS and isinstance(result, RelationResult):
        body = {
            "contexts": [asdict(item) for item in result.contexts],
            "relations": [
                MeetingRelationBody.of(item).model_dump(mode="json") for item in result.relations
            ],
        }
    elif region is AnalysisRegion.EVALUATION and isinstance(result, EvaluationResult):
        body = asdict(result)
    else:
        raise ValueError("보관 영역과 결과 종류가 다릅니다")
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
