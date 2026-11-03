"""원장 변경을 heymoa-server 의 apply 요청으로 적습니다."""

import json
from collections.abc import Sequence

from heymoa.application.dto.live import (
    ChangeDto,
    ChangeResultDto,
    CitationDto,
    ClassificationResultDto,
    DroppedDto,
    LiveSnapshotDto,
)
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.domain.value_objects.change import DropReason, Operation

__all__ = ["JsonApplyRequestWriter", "build_apply_request"]

type WireObject = dict[str, object]


class JsonApplyRequestWriter(ApplyRequestWriter):
    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        return build_apply_request(
            from_sequence=snapshot.from_sequence,
            to_sequence=snapshot.to_sequence,
            changes=result.changes,
            drops=result.drops,
        )

    async def write_unprocessable(self, from_sequence: int, to_sequence: int) -> bytes:
        body: WireObject = {
            "fromSequence": from_sequence,
            "toSequence": to_sequence,
            "deltas": [],
            "drops": [DropReason.UNPROCESSABLE.value],
        }
        return json.dumps(body, separators=(",", ":")).encode()


def build_apply_request(
    *,
    from_sequence: int,
    to_sequence: int,
    changes: Sequence[ChangeDto],
    drops: Sequence[DroppedDto],
) -> bytes:
    """원장 변경을 `ApplyTranscriptAnalysisRunRequest` JSON 으로 적습니다. **이름만 옮깁니다.**

    무엇이 CREATE 이고 어느 발화를 인용하는지는 `derive_changes` 가 정했습니다. 여기서
    다시 판정하면 두 곳이 갈립니다.

    Args:
        from_sequence: 배치 시작 sequence. 서버가 배치 안 인용의 하한으로 씁니다.
        to_sequence: 배치 끝 sequence. `REFERENCES` 인용은 이 값 이하 어디든 됩니다.
        changes: 적용 순서대로의 변경. 배열 순서가 곧 적용 순서라 ordinal 은 싣지 않습니다.
        drops: 보내기 전에 버린 출력. 사유 이름만 나갑니다.

    Returns:
        UTF-8 JSON 바이트. 이스케이프 없이 그대로 나가야 서버의 NFC 길이 계산과 맞습니다.
    """
    body: WireObject = {
        "fromSequence": from_sequence,
        "toSequence": to_sequence,
        "deltas": [_to_delta(change) for change in changes],
        "drops": [drop.reason.value for drop in drops],
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def _to_delta(change: ChangeDto) -> WireObject:
    body: WireObject = {"operation": change.operation.value}
    if change.target is not None:
        body["targetProposalId"] = change.target.id.to_string()
        body["expectedTargetRevision"] = change.target.revision
    if change.kind is not None:
        body["resultKind"] = change.kind.value
    if change.content is not None:
        body["content"] = change.content
    if change.operation is Operation.RESOLVE:
        # 인용은 결과 명제마다 갑니다. 질문 자체에는 인용이 없습니다.
        body["results"] = [_to_result(result) for result in change.results]
    else:
        body["citations"] = _to_citations(change.citations)
    return body


def _to_result(result: ChangeResultDto) -> WireObject:
    return {
        "resultKind": result.kind.value,
        "content": result.content,
        "citations": _to_citations(result.citations),
    }


def _to_citations(citations: Sequence[CitationDto]) -> list[WireObject]:
    return [
        {"segmentId": item.utterance.segment_id.to_string(), "role": item.role.value}
        for item in citations
    ]
