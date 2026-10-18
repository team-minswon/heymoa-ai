import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    SUMMARY_SHAPE_RETIRED,
    AnalysisRegion,
    ItemEnrichmentResultDto,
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
    """`{"callback_url", "input_version", "inputs", "requested"}` 의 보관 바이트입니다.

    입력 본문은 `input_version` 이 이미 만든 바이트를 키 정렬 순서 자리에 끼워 한 번만 직렬화합니다.
    token은 호출 시점에 신뢰 출처 정책으로 다시 얻고 보관하지 않습니다.
    """
    head = to_archive_json({"callback_url": job.callback.url, "input_version": job.input_version})
    tail = to_archive_json({"requested": sorted(job.requested)})
    return head[:-1] + b',"inputs":' + _input_json(job.inputs) + b"," + tail[1:]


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
        or (
            region is AnalysisRegion.ITEM_ENRICHMENT and isinstance(result, ItemEnrichmentResultDto)
        )
    ):
        raise ValueError("보관 영역과 결과 종류가 다릅니다")
    # 내부 보관 형식의 첫 버전입니다. 버전 없는 기존 본문은 읽을 때 그대로 보존합니다.
    body = {"format_version": 1, **asdict(result)}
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
    retired = _retired(region, body) if value["failure"] is None else None
    if retired is not None:
        return ArchivedRegionDto(region, None, None, retired)
    return ArchivedRegionDto(
        region,
        parse_tsid(value["version"]) if value["version"] else None,
        body,
        RegionFailureDto(**value["failure"]) if value["failure"] is not None else None,
    )


def _retired(region: AnalysisRegion, body: bytes | None) -> RegionFailureDto | None:
    """다시 보낼 wire 모양이 없는 옛 성공 본문을 실패로 돌려줍니다.

    평가 전부, 안건 묶음 모양의 요약, 안건 확정 전(APP-1054)의 연속 구간 모양 요약입니다.
    """
    if region is AnalysisRegion.EVALUATION:
        return EVALUATION_RETIRED
    if region is AnalysisRegion.SUMMARY and body is not None:
        sections = json.loads(body).get("sections")
        if sections is None or any("completed" not in s for s in sections):
            return SUMMARY_SHAPE_RETIRED
    return None


def input_version(inputs: MeetingInputDto) -> str:
    """AI가 받은 전체 원본과 읽기 사실의 버전을 계산합니다."""
    return sha256(_input_json(inputs)).hexdigest()


_last_dumped: tuple[MeetingInputDto, bytes] | None = None


def _input_json(inputs: MeetingInputDto) -> bytes:
    """입력 본문의 보관 바이트입니다. 접수 하나가 버전 계산과 보관에 같은 입력을 연달아 넘겨 마지막 하나를 기억합니다."""
    # ponytail: 한 칸짜리 기억입니다. 접수가 서로 끼어들면 다시 직렬화할 뿐 결과는 같습니다.
    global _last_dumped
    last = _last_dumped
    if last is not None and last[0] is inputs:
        return last[1]
    dumped = to_archive_json(_input_body(inputs))
    _last_dumped = (inputs, dumped)
    return dumped


def _input_body(inputs: MeetingInputDto) -> dict[str, Any]:
    body = asdict(inputs)
    # APP-922 에서 뺀 read 칸을 옛 요청이 늘 보내던 값으로 채워 접수 중인 실행의 digest·snapshot 을 지킵니다.
    body["read"].update(_RETIRED_READ)
    if inputs.read.apply_order_known:
        del body["read"]["apply_order_known"]
    # 출처가 없는 기존 요청은 새 필드 도입 전 digest와 snapshot을 그대로 유지합니다.
    if inputs.read.speaker_source_segment_ids is None:
        del body["read"]["speaker_source_segment_ids"]
    _omit_unknown_task_status(body["proposals"])
    if not inputs.prior_notes:
        del body["prior_notes"]
    else:
        for note in body["prior_notes"]:
            _omit_unknown_task_status(note["proposals"])
            for agenda in note["agendas"]:
                if agenda["previous"] is None:
                    del agenda["previous"]
    return body


def _omit_unknown_task_status(proposals: list[dict[str, Any]]) -> None:
    # 업무 상태를 보내지 않던 옛 요청의 digest와 snapshot을 유지합니다.
    for proposal in proposals:
        if proposal["task_status"] is None:
            del proposal["task_status"]


_RETIRED_READ = {
    "transcript_revision": None,
    "speaker_revision": None,
    "speaker_source_revision": None,
    "complete": True,
    "consistent": True,
}


def snapshot_references(snapshot: bytes) -> tuple[Tsid, Tsid]:
    value = json.loads(snapshot)
    return parse_tsid(value["inputs"]["note_id"]), parse_tsid(value["inputs"]["project_id"])
