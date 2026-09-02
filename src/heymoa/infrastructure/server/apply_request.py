"""원장 변경을 heymoa-server 의 apply 요청으로 적습니다."""

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime

from heymoa.application.dto.live import Change, ChangeResult, Citation, Dropped
from heymoa.application.dto.live.dispatch import PreparedApply
from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.domain.value_objects.change import Operation

__all__ = ["JsonApplyRequestWriter", "build_apply_request"]

type WireObject = dict[str, object]


class JsonApplyRequestWriter(ApplyRequestWriter):
    async def write(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        """한 주기의 판정을 apply 요청 바이트로 적습니다.

        Args:
            snapshot: 이 주기가 읽은 스냅샷. 배치 구간 `from_sequence`·`to_sequence` 만 씁니다.
            result: 파생된 변경과 탈락. `changes`·`drops` 만 씁니다.
            run_key: 계약이 받지 않아 버립니다. port 시그니처 때문에 남아 있습니다.
            run_started_at: 위와 같습니다.
            run_completed_at: 위와 같습니다.

        Returns:
            보낸 바이트와 그 sha256. 해시는 wire 에서 사라졌지만 원장
            (`live_context_attempts.payload_hash`)이 아직 요구해서 채웁니다. 칸이 없어지면 같이 지웁니다.
        """
        payload = build_apply_request(
            from_sequence=snapshot.from_sequence,
            to_sequence=snapshot.to_sequence,
            changes=result.changes,
            drops=result.drops,
        )
        return PreparedApply(payload=payload, payload_hash=hashlib.sha256(payload).hexdigest())


def build_apply_request(
    *,
    from_sequence: int,
    to_sequence: int,
    changes: Sequence[Change],
    drops: Sequence[Dropped],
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


def _to_delta(change: Change) -> WireObject:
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


def _to_result(result: ChangeResult) -> WireObject:
    return {
        "resultKind": result.kind.value,
        "content": result.content,
        "citations": _to_citations(result.citations),
    }


def _to_citations(citations: Sequence[Citation]) -> list[WireObject]:
    return [
        {"segmentId": item.utterance.segment_id.to_string(), "role": item.role.value}
        for item in citations
    ]
