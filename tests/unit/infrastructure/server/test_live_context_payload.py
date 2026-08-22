import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from importlib import import_module
from typing import cast

import pytest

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
    ResolveResult,
    RetractDelta,
    ShortlistedCandidate,
)
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    DropReason,
    EvidenceRole,
    LineSource,
    SelectionChannel,
)

RUN_KEY = parse_tsid("0K9GVJT2C4Q2A")
TARGET = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
STARTED_AT = datetime(2026, 8, 21, 1, 2, 3, 123000, tzinfo=UTC)
COMPLETED_AT = datetime(2026, 8, 21, 1, 2, 3, 456000, tzinfo=UTC)
SPEC_GOLDEN_BYTES = (
    b'{"drops":[{"rawDelta":{"\xc3\xa9":"Caf\xc3\xa9"}}],'
    b'"runCompletedAt":"2026-08-21T01:02:03.456Z",'
    b'"runStartedAt":"2026-08-21T01:02:03.123Z"}'
)
SPEC_GOLDEN_HASH = "32b974c044b0994079c20c4e083095a18ee58080b378abd4d901ce19c7b992dd"
EMPTY_PAYLOAD_HASH = "80bdb01813c8d744d31b7282292d9239b51b4e05240e25530be94cb9df3faaed"
EMPTY_PAYLOAD_BYTES = (
    b'{"deltas":[],"drops":[],"fromSequence":1,"modelVersion":"model-v1",'
    b'"partialInvalid":false,"payloadHash":"80bdb01813c8d744d31b7282292d9239b51b4e05240e25530be94cb9df3faaed",'
    b'"promptVersion":"prompt-v1","rawDeltaCount":0,"rawDeltaSaturated":false,'
    b'"renderedLineMap":[],"runCompletedAt":"2026-08-21T01:02:03.456Z",'
    b'"runStartedAt":"2026-08-21T01:02:03.123Z","semanticUnitCount":0,'
    b'"semanticUnitSaturated":false,"shortlist":[],"shortlistVersion":"v1",'
    b'"snapshotKey":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
    b'"toSequence":1,"tokenizerVersion":"tokenizer-v1"}'
)


def _codec() -> ApplyPayloadCodec:
    try:
        module = import_module("heymoa.infrastructure.server.live_context_payload")
    except ModuleNotFoundError:
        pytest.fail("canonical apply payload codec module이 아직 없습니다")
    codec_type = getattr(module, "CanonicalApplyPayloadCodec", None)
    assert codec_type is not None
    return cast(type[ApplyPayloadCodec], codec_type)()


def _canonicalize(value: object) -> bytes:
    module = import_module("heymoa.infrastructure.server.live_context_payload")
    canonicalize = cast(Callable[[object], bytes], vars(module)["_canonicalize"])
    return canonicalize(value)


def _snapshot() -> ClassificationSnapshot:
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=parse_tsid("0K9GVJT2C4Q2D"),
        meeting_ended=False,
        max_sequence=1,
        boundary_sequence=None,
        from_sequence=1,
        to_sequence=1,
        batch=(),
        before_sequence=(),
        candidates=(),
    )


def _line() -> RenderedLine:
    return RenderedLine(1, LineSource.BATCH, SEGMENT, 1, 0, 4, "b" * 64)


def _evidence(role: EvidenceRole = EvidenceRole.SUPPORTS) -> tuple[ResolvedEvidence, ...]:
    return (ResolvedEvidence(role, _line()),)


def _result(
    *,
    deltas: tuple[ResolvedDelta, ...] = (),
    drops: tuple[DroppedDelta, ...] = (),
    semantic_unit_count: int = 0,
) -> ClassificationResult:
    return ClassificationResult(
        raw_delta_count=len(deltas) + len(drops),
        deltas=deltas,
        drops=drops,
        line_map=(_line(),) if deltas else (),
        shortlist=(ShortlistedCandidate(1, TARGET, SelectionChannel.HYBRID),) if deltas else (),
        partial_invalid=bool(drops),
        semantic_unit_count=semantic_unit_count,
        raw_delta_saturated=len(deltas) + len(drops) == 7,
        semantic_unit_saturated=semantic_unit_count == 7,
        model_version="model-v1",
        prompt_version="prompt-v1",
        tokenizer_version="tokenizer-v1",
        shortlist_version="v1",
    )


async def _prepare(
    result: ClassificationResult,
    *,
    run_key: Tsid = RUN_KEY,
    started_at: datetime = STARTED_AT,
    completed_at: datetime = COMPLETED_AT,
) -> PreparedApply:
    return await _codec().prepare(
        _snapshot(),
        result,
        run_key=run_key,
        run_started_at=started_at,
        run_completed_at=completed_at,
    )


def _all_operations() -> tuple[ResolvedDelta, ...]:
    return (
        CreateDelta(0, CandidateKind.DECISION, "Cafe\u0301", _evidence(), (_line(),)),
        AmendDelta(1, TARGET, 1, "amend", _evidence(), (_line(),)),
        CorrectDelta(
            2,
            TARGET,
            1,
            "correct",
            _evidence() + _evidence(EvidenceRole.REFUTES),
            (_line(),),
        ),
        RetractDelta(3, TARGET, 1, _evidence(EvidenceRole.RETRACTS), (_line(),)),
        ResolveDelta(
            4,
            TARGET,
            1,
            (
                ResolveResult(0, CandidateKind.DECISION, "answer", _evidence(), (_line(),)),
                ResolveResult(1, CandidateKind.INSIGHT, "detail", _evidence(), (_line(),)),
            ),
        ),
        ReaffirmDelta(5, TARGET, 1, _evidence(), (_line(),)),
    )


async def test_실제_DTO유형으로_여섯_operation과_중첩_provenance를_직렬화합니다() -> None:
    drops = (
        DroppedDelta(
            6,
            DropReason.SCHEMA_INVALID,
            {
                "operation": "MALICIOUS_SELF_REPORT",
                "nested": {"e\u0301": "Cafe\u0301"},
                "numbers": [True, 1, 1.5],
            },
        ),
    )

    prepared = await _prepare(_result(deltas=_all_operations(), drops=drops, semantic_unit_count=7))
    body = json.loads(prepared.payload)

    assert [item["operation"] for item in body["deltas"]] == [
        "CREATE",
        "AMEND",
        "CORRECT",
        "RETRACT",
        "RESOLVE",
        "REAFFIRM",
    ]
    assert [item["resultKind"] for item in body["deltas"][4]["results"]] == [
        "DECISION",
        "INSIGHT",
    ]
    assert body["deltas"][0]["content"] == "Caf\u00e9"
    assert body["deltas"][0]["evidence"] == [{"role": "SUPPORTS", "line": 1}]
    assert body["deltas"][0]["contextAnchors"] == [1]
    assert body["drops"] == [
        {
            "outputOrdinal": 6,
            "reason": "SCHEMA_INVALID",
            "rawDelta": {
                "operation": "MALICIOUS_SELF_REPORT",
                "nested": {"\u00e9": "Caf\u00e9"},
                "numbers": [True, 1, 1.5],
            },
        }
    ]
    assert body["renderedLineMap"] == [
        {
            "line": 1,
            "source": "BATCH",
            "segmentId": SEGMENT.to_string(),
            "sequence": 1,
            "startOffset": 0,
            "endOffset": 4,
            "renderedTextHash": "b" * 64,
        }
    ]
    assert body["shortlist"] == [
        {"ordinal": 1, "candidateId": TARGET.to_string(), "channel": "HYBRID"}
    ]
    assert "runKey" not in body
    assert prepared.payload_hash == body["payloadHash"]


async def test_최종_hash가_실린_bytes를_그대로_저장하고_PUT할_수_있습니다() -> None:
    prepared = await _prepare(_result())

    assert prepared == PreparedApply(payload=EMPTY_PAYLOAD_BYTES, payload_hash=EMPTY_PAYLOAD_HASH)
    persisted_bytes = prepared.payload
    put_bytes = persisted_bytes
    assert put_bytes is persisted_bytes


def test_APP_452_Python_Kotlin_golden_bytes와_hash를_재현합니다() -> None:
    canonical = _canonicalize(
        {
            "drops": [{"rawDelta": {"e\u0301": "Cafe\u0301"}}],
            "runCompletedAt": "2026-08-21T01:02:03.456Z",
            "runStartedAt": "2026-08-21T01:02:03.123Z",
        }
    )

    assert canonical == SPEC_GOLDEN_BYTES
    assert hashlib.sha256(canonical).hexdigest() == SPEC_GOLDEN_HASH


async def test_NFC정규화뒤_같아지는_key는_덮어쓰지_않고_거부합니다() -> None:
    drops = (DroppedDelta(0, DropReason.SCHEMA_INVALID, {"e\u0301": 1, "\u00e9": 2}),)

    with pytest.raises(ValueError):
        await _prepare(_result(drops=drops))


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), float("-inf"), 2**53],
    ids=["NaN", "Infinity", "negative-Infinity", "unsafe-integer"],
)
async def test_RFC_8785로_표현할_수_없는_number는_거부합니다(value: int | float) -> None:
    drops = (DroppedDelta(0, DropReason.SCHEMA_INVALID, {"value": value}),)

    with pytest.raises(ValueError):
        await _prepare(_result(drops=drops))


@pytest.mark.parametrize(
    ("started_at", "completed_at"),
    [
        (STARTED_AT.replace(tzinfo=None), COMPLETED_AT),
        (STARTED_AT.astimezone(timezone(timedelta(hours=9))), COMPLETED_AT),
        (STARTED_AT.replace(microsecond=123456), COMPLETED_AT),
        (COMPLETED_AT, STARTED_AT),
    ],
    ids=["timezone-naive", "non-UTC", "sub-millisecond", "reversed"],
)
async def test_timestamp는_UTC_millisecond와_시간순서를_검증합니다(
    started_at: datetime, completed_at: datetime
) -> None:
    with pytest.raises(ValueError):
        await _prepare(_result(), started_at=started_at, completed_at=completed_at)


async def test_noncanonical_runKey는_body밖_path값이어도_거부합니다() -> None:
    class NonCanonicalRunKey:
        def to_string(self) -> str:
            return "not-a-canonical-tsid"

    with pytest.raises(ValueError):
        await _prepare(_result(), run_key=cast(Tsid, NonCanonicalRunKey()))
