import hashlib
import re
import unicodedata
from datetime import datetime, timedelta
from typing import cast

import rfc8785

from heymoa.application.dto.live_context import (
    AmendDelta,
    ClassificationResult,
    ClassificationSnapshot,
    CorrectDelta,
    CreateDelta,
    DroppedDelta,
    ReaffirmDelta,
    RenderedLine,
    ResolvedDelta,
    ResolveDelta,
    ResolvedEvidence,
    RetractDelta,
    ShortlistedCandidate,
)
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.identifiers.tsid import CANONICAL_TSID
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.domain.value_objects.live_context import SelectionChannel

__all__ = ["WIRE_CHANNEL", "WIRE_SHORTLIST_VERSION", "CanonicalApplyPayloadCodec"]

WIRE_SHORTLIST_VERSION = {"v4": "v1"}
"""**계약이 아직 `v1` 만 받아서 우리 값을 그 이름으로 바꿔 보냅니다.**

`contracts/specs/openapi3-ai.yml` 이 아니라 `openapi3-server.yml` 이 이 값을 `enum: [v1]` 로
못박고 있고, 그 파일은 heymoa-server 의 빌드 생성물이라 우리가 못 고칩니다. 안 바꾸면
`CONTEXT_APPLY_INVALID` 로 **실시간 lane 이 한 건도 적용되지 않습니다** — 실제로 그 상태였습니다.

**대가가 있습니다.** 우리 원장(`live_context_attempts.payload`)에 남는 값이 실제로 쓴
알고리즘과 다릅니다. server 는 이 값을 저장하지 않으므로 새는 곳은 우리 원장 하나입니다.
내부 값(`ClassificationPolicy.shortlist_version`)은 `v4` 그대로라 지표와 로그는 진실을 냅니다.

**server 가 v4 를 받으면 이 표를 통째로 지웁니다.** 그때 남는 것이 없어야 하므로 여기 한
곳에만 둡니다."""

WIRE_CHANNEL = {
    SelectionChannel.SURFACE: "KIND_LEXICAL",
    SelectionChannel.SEMANTIC: "HYBRID",
    SelectionChannel.IDENTIFIER: "RECENT",
}
"""같은 이유로 축 이름도 옛 vocabulary 로 바꿔 보냅니다.

**뜻이 같아서가 아니라 칸이 셋뿐이라 빌리는 것입니다.** v1 의 `HYBRID` 는 표면형
가중합이고 우리 것은 임베딩 cosine 이며, `RECENT` 는 후보가 만들어진 시각인데 우리
`IDENTIFIER` 는 근거 sequence 의 근접입니다."""

type CanonicalValue = (
    str | int | float | bool | None | list[CanonicalValue] | dict[str, CanonicalValue]
)
_RUN_KEY = re.compile(CANONICAL_TSID)
"""**opaque 멱등키가 아니라 canonical TSID 입니다.**

server 가 path 식별자를 TSID 로 통일했고(APP-453), 그 결정은 docs `adr/0001-tsid-external-id.md`
가 갖습니다. 여기서 형식을 다시 적지 않고 발급자와 같은 것을 씁니다 — 두 벌이 되면 갈립니다.
"""


class CanonicalApplyPayloadCodec(ApplyPayloadCodec):
    async def prepare(
        self,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        *,
        run_key: str,
        run_started_at: datetime,
        run_completed_at: datetime,
    ) -> PreparedApply:
        _validate_run_key(run_key)
        started_at = _timestamp(run_started_at)
        completed_at = _timestamp(run_completed_at)
        if run_started_at > run_completed_at:
            raise ValueError("run timestamp 순서가 올바르지 않습니다")

        body = _body(snapshot, result, started_at, completed_at)
        payload_hash = hashlib.sha256(_canonicalize(body)).hexdigest()
        body["payloadHash"] = payload_hash
        return PreparedApply(payload=_canonicalize(body), payload_hash=payload_hash)


def _body(
    snapshot: ClassificationSnapshot,
    result: ClassificationResult,
    started_at: str,
    completed_at: str,
) -> dict[str, CanonicalValue]:
    return {
        "schemaVersion": 1,
        "snapshotKey": snapshot.snapshot_key,
        "fromSequence": snapshot.from_sequence,
        "toSequence": snapshot.to_sequence,
        # **숫자든 null이든 항상 싣습니다.** 없으면 받는 쪽이 렌더 결과로 되짚고,
        # 렌더는 300-token 예산에서 잘리므로 snapshotKey가 반드시 갈립니다.
        "contextFromSequence": snapshot.context_from_sequence,
        "modelVersion": result.model_version,
        "promptVersion": result.prompt_version,
        "tokenizerVersion": result.tokenizer_version,
        "shortlistVersion": WIRE_SHORTLIST_VERSION.get(
            result.shortlist_version, result.shortlist_version
        ),
        "renderedLineMap": [_rendered_line(line) for line in result.line_map],
        "shortlist": [_shortlisted_candidate(item) for item in result.shortlist],
        "rawDeltaCount": result.raw_delta_count,
        "semanticUnitCount": result.semantic_unit_count,
        "deltas": [_delta(delta) for delta in result.deltas],
        "drops": [_drop(drop) for drop in result.drops],
        "partialInvalid": result.partial_invalid,
        "rawDeltaSaturated": result.raw_delta_saturated,
        "semanticUnitSaturated": result.semantic_unit_saturated,
        "runStartedAt": started_at,
        "runCompletedAt": completed_at,
    }


def _rendered_line(line: RenderedLine) -> dict[str, CanonicalValue]:
    return {
        "line": line.line,
        "source": line.source.value,
        "segmentId": line.segment_id.to_string(),
        "sequence": line.sequence,
        "startOffset": line.start_offset,
        "endOffset": line.end_offset,
        "renderedTextHash": line.rendered_text_hash,
    }


def _shortlisted_candidate(item: ShortlistedCandidate) -> dict[str, CanonicalValue]:
    return {
        "ordinal": item.ordinal,
        "candidateId": item.candidate_id.to_string(),
        "channel": WIRE_CHANNEL.get(item.channel, item.channel.value),
    }


def _delta(delta: ResolvedDelta) -> dict[str, CanonicalValue]:
    delta_type = type(delta)
    if delta_type is CreateDelta:
        return _create_delta(cast(CreateDelta, delta))
    if delta_type is AmendDelta:
        return _content_delta("AMEND", cast(AmendDelta, delta))
    if delta_type is CorrectDelta:
        return _content_delta("CORRECT", cast(CorrectDelta, delta))
    if delta_type is RetractDelta:
        return _evidence_delta("RETRACT", cast(RetractDelta, delta))
    if delta_type is ResolveDelta:
        return _resolve_delta(cast(ResolveDelta, delta))
    if delta_type is ReaffirmDelta:
        return _evidence_delta("REAFFIRM", cast(ReaffirmDelta, delta))
    raise ValueError("지원하지 않는 resolved delta 유형입니다")


def _create_delta(delta: CreateDelta) -> dict[str, CanonicalValue]:
    return {
        "outputOrdinal": delta.output_ordinal,
        "operation": "CREATE",
        "resultKind": delta.result_kind.value,
        "content": delta.content,
        "evidence": _evidence(delta.evidence),
        "contextAnchors": _anchors(delta.context_anchors),
    }


def _content_delta(operation: str, delta: AmendDelta | CorrectDelta) -> dict[str, CanonicalValue]:
    body = _target_delta(operation, delta)
    body.update(
        {
            "content": delta.content,
            "evidence": _evidence(delta.evidence),
            "contextAnchors": _anchors(delta.context_anchors),
        }
    )
    return body


def _evidence_delta(
    operation: str, delta: RetractDelta | ReaffirmDelta
) -> dict[str, CanonicalValue]:
    body = _target_delta(operation, delta)
    body.update(
        {
            "evidence": _evidence(delta.evidence),
            "contextAnchors": _anchors(delta.context_anchors),
        }
    )
    return body


def _resolve_delta(delta: ResolveDelta) -> dict[str, CanonicalValue]:
    body = _target_delta("RESOLVE", delta)
    body["results"] = [
        {
            "resultOrdinal": result.result_ordinal,
            "resultKind": result.result_kind.value,
            "content": result.content,
            "evidence": _evidence(result.evidence),
            "contextAnchors": _anchors(result.context_anchors),
        }
        for result in delta.results
    ]
    return body


def _target_delta(
    operation: str,
    delta: AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta,
) -> dict[str, CanonicalValue]:
    return {
        "outputOrdinal": delta.output_ordinal,
        "operation": operation,
        "targetCandidateId": delta.target_candidate_id.to_string(),
        "expectedTargetRevision": delta.expected_target_revision,
    }


def _evidence(items: tuple[ResolvedEvidence, ...]) -> list[CanonicalValue]:
    """명제와 발화를 잇는 간선입니다. **계약이 `role` 과 `line` 둘만 받습니다.**

    `segmentId` 와 `sequence` 도 보내고 있었는데 server 가 `additionalProperties: false` 로
    거절합니다 — 실제로 delta 가 실린 apply 가 전부 400 이었습니다.

    **빼도 간선은 안 사라집니다.** 같은 payload 의 `renderedLineMap` 이 그 cycle 의
    `line → segmentId · sequence` 를 그대로 들고 갑니다. 두 벌로 보내던 것을 한 벌로
    줄이는 것이지 정보를 버리는 것이 아닙니다.
    """
    return [{"role": item.role.value, "line": item.line.line} for item in items]


def _anchors(items: tuple[RenderedLine, ...]) -> list[CanonicalValue]:
    return [item.line for item in items]


def _drop(drop: DroppedDelta) -> dict[str, CanonicalValue]:
    return {
        "outputOrdinal": drop.output_ordinal,
        "reason": drop.reason.value,
        "rawDelta": drop.raw_delta,
    }


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("run timestamp는 UTC timezone-aware 값이어야 합니다")
    if value.microsecond % 1000:
        raise ValueError("run timestamp는 millisecond precision이어야 합니다")
    return (
        f"{value.year:04d}-{value.month:02d}-{value.day:02d}T"
        f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}."
        f"{value.microsecond // 1000:03d}Z"
    )


def _validate_run_key(run_key: str) -> None:
    if not isinstance(run_key, str) or _RUN_KEY.fullmatch(run_key) is None:
        raise ValueError("runKey가 opaque wire 계약과 다릅니다")


def _canonicalize(value: object) -> bytes:
    normalized = _normalize(value)
    try:
        return rfc8785.dumps(normalized)
    except rfc8785.CanonicalizationError as error:
        raise ValueError("RFC 8785로 표현할 수 없는 payload입니다") from error


def _normalize(value: object) -> CanonicalValue:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        normalized: dict[str, CanonicalValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object key는 문자열이어야 합니다")
            normalized_key = unicodedata.normalize("NFC", key)
            if normalized_key in normalized:
                raise ValueError("NFC 정규화 뒤 object key가 충돌합니다")
            normalized[normalized_key] = _normalize(item)
        return normalized
    raise ValueError("JSON payload에 지원하지 않는 값이 있습니다")
