"""원장 변경을 heymoa-server 의 apply 요청으로 적습니다."""

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime

from heymoa.application.dto.live import Change, ChangeResult, Citation, Dropped
from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.domain.value_objects.live_context import Operation

__all__ = ["ApplyRequestCodec", "build_apply_request"]

type WireObject = dict[str, object]


class ApplyRequestCodec(ApplyPayloadCodec):
    """port 가 아직 runKey 와 시각을 넘기지만 계약이 받지 않아 여기서 끝납니다.

    `payload_hash` 도 wire 에서 사라졌습니다. 원장(`live_context_attempts.payload_hash`)이
    아직 그 칸을 요구해서 보낸 바이트의 sha256 을 채웁니다 — 칸이 없어지면 같이 지웁니다.
    """

    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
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
    """원장 변경을 `ApplyTranscriptAnalysisRunRequest` 로 적습니다. **이름만 옮깁니다.**

    무엇이 CREATE 이고 어느 발화를 인용하는지는 `derive_changes` 가 정했습니다. 여기서
    다시 판정하면 두 곳이 갈립니다. 배열 순서가 곧 적용 순서라 ordinal 은 싣지 않습니다.
    """
    body: WireObject = {
        "fromSequence": from_sequence,
        "toSequence": to_sequence,
        "deltas": [_delta(change) for change in changes],
        "drops": [drop.reason.value for drop in drops],
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def _delta(change: Change) -> WireObject:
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
        body["results"] = [_result(result) for result in change.results]
    else:
        body["citations"] = _citations(change.citations)
    return body


def _result(result: ChangeResult) -> WireObject:
    return {
        "resultKind": result.kind.value,
        "content": result.content,
        "citations": _citations(result.citations),
    }


def _citations(citations: Sequence[Citation]) -> list[WireObject]:
    return [
        {"segmentId": item.utterance.segment_id.to_string(), "role": item.role.value}
        for item in citations
    ]
