import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import cast

import pytest

from heymoa.application.dto.live_context import (
    DroppedDelta,
    JsonValue,
)
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_context import DropReason
from heymoa.infrastructure.server.live_context_payload import _canonicalize
from tests.unit.infrastructure.server.live_context_payload_fixtures import (
    COMPLETED_AT,
    SEGMENT,
    STARTED_AT,
    TARGET,
    _all_body,
    _all_result,
    _prepare,
    _result,
)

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


async def test_실제_DTO유형이_여섯_operation_discriminator를_결정합니다() -> None:
    body = await _all_body()

    deltas = cast(list[dict[str, object]], body["deltas"])
    assert [item["operation"] for item in deltas] == [
        "CREATE",
        "AMEND",
        "CORRECT",
        "RETRACT",
        "RESOLVE",
        "REAFFIRM",
    ]
    assert cast(list[dict[str, object]], body["drops"])[0]["rawDelta"] == {
        "operation": "MALICIOUS_SELF_REPORT",
        "nested": {"\u00e9": "Caf\u00e9"},
        "numbers": [True, 1, 1.5],
    }


async def test_RESOLVE_results는_중첩_evidence와_contextAnchors를_보존합니다() -> None:
    deltas = cast(list[dict[str, object]], (await _all_body())["deltas"])

    assert deltas[4]["results"] == [
        {
            "resultOrdinal": 0,
            "resultKind": "DECISION",
            "content": "answer",
            "evidence": [{"role": "SUPPORTS", "line": 1}],
            "contextAnchors": [1],
        },
        {
            "resultOrdinal": 1,
            "resultKind": "INSIGHT",
            "content": "detail",
            "evidence": [{"role": "SUPPORTS", "line": 1}],
            "contextAnchors": [1],
        },
    ]


async def test_CREATE와_drop의_NFC_provenance를_보존합니다() -> None:
    body = await _all_body()
    deltas = cast(list[dict[str, object]], body["deltas"])

    assert deltas[0] == {
        "outputOrdinal": 0,
        "operation": "CREATE",
        "resultKind": "DECISION",
        "content": "Caf\u00e9",
        "evidence": [{"role": "SUPPORTS", "line": 1}],
        "contextAnchors": [1],
    }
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


async def test_renderedLineMap과_shortlist를_보존합니다() -> None:
    prepared = await _prepare(_all_result())
    body = cast(dict[str, object], json.loads(prepared.payload))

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


@pytest.mark.parametrize(
    "raw_delta",
    [
        {"e\u0301": 1, "\u00e9": 2},
        {"outer": [{"e\u0301": 1, "\u00e9": 2}]},
    ],
    ids=["top-level", "nested-list-object"],
)
async def test_NFC정규화뒤_같아지는_key는_깊이와_무관하게_거부합니다(
    raw_delta: dict[str, object],
) -> None:
    drops = (DroppedDelta(0, DropReason.SCHEMA_INVALID, cast(JsonValue, raw_delta)),)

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
