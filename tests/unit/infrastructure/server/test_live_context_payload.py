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
    _snapshot,
)

_EVIDENCE = {"role": "SUPPORTS", "line": 1}
"""**계약이 `role` 과 `line` 둘만 받습니다.**

`segmentId`·`sequence` 도 싣고 있었는데 server 가 `additionalProperties: false` 로 거절해서
delta 가 실린 apply 가 전부 400 이었습니다. 컨테이너로 띄워서야 나왔습니다.

빼도 원문은 못 잃습니다 — 같은 payload 의 `renderedLineMap` 이 그 cycle 의
`line → segmentId · sequence` 를 그대로 들고 갑니다.
"""


SPEC_GOLDEN_BYTES = (
    b'{"drops":[{"rawDelta":{"\xc3\xa9":"Caf\xc3\xa9"}}],'
    b'"runCompletedAt":"2026-08-21T01:02:03.456Z",'
    b'"runStartedAt":"2026-08-21T01:02:03.123Z","schemaVersion":1}'
)
SPEC_GOLDEN_HASH = "f4e08e867e829eef2f1d3af96331f82ac3dc32bce0028ead3c6552a96c8f9a60"
EMPTY_PAYLOAD_HASH = "f967d01bea4bc2813b717ac644cc658fd238e33f67a00e1f142337ab6b990e87"
EMPTY_PAYLOAD_BYTES = (
    b'{"contextFromSequence":null,"deltas":[],"drops":[],"fromSequence":1,'
    b'"modelVersion":"model-v1",'
    b'"partialInvalid":false,"payloadHash":"f967d01bea4bc2813b717ac644cc658fd238e33f67a00e1f142337ab6b990e87",'
    b'"promptVersion":"prompt-v1","rawDeltaCount":0,"rawDeltaSaturated":false,'
    b'"renderedLineMap":[],"runCompletedAt":"2026-08-21T01:02:03.456Z",'
    b'"runStartedAt":"2026-08-21T01:02:03.123Z","schemaVersion":1,"semanticUnitCount":0,'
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
            "evidence": [_EVIDENCE],
            "contextAnchors": [1],
        },
        {
            "resultOrdinal": 1,
            "resultKind": "INSIGHT",
            "content": "detail",
            "evidence": [_EVIDENCE],
            "contextAnchors": [1],
        },
    ]


async def test_CREATE와_drop의_NFC_provenance를_보존합니다() -> None:
    body = await _all_body()
    deltas = cast(list[dict[str, object]], body["deltas"])

    assert deltas[0] == {
        "outputOrdinal": 0,
        "operation": "CREATE",
        "resultKind": "AGENDA",
        "content": "Caf\u00e9",
        "evidence": [_EVIDENCE],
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
        # **계약이 옛 vocabulary 만 받습니다.** 우리 축은 `SEMANTIC` 이고 wire 에서만
        # `HYBRID` 자리를 빌립니다 — 뜻이 같아서가 아닙니다(`WIRE_CHANNEL`).
        {"ordinal": 1, "candidateId": TARGET.to_string(), "channel": "HYBRID"}
    ]
    assert "runKey" not in body
    assert body["schemaVersion"] == 1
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
            "schemaVersion": 1,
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


@pytest.mark.parametrize(
    "run_key",
    (
        "공백 포함 run key",
        # **옛 opaque 정규식에는 맞는 값입니다.** 이것이 없으면 검증이 통째로 되돌아가도
        # 테스트가 통과합니다 — 막는 게 없는 회귀 검사가 됩니다.
        "legacy_key",
        "0K9GVJT2C4Q1",  # 12자
        "ZK9GVJT2C4Q1Z",  # 첫 글자가 F를 넘음
        "0k9gvjt2c4q1z",  # 소문자
    ),
)
async def test_canonical_TSID가_아닌_runKey는_거부합니다(run_key: str) -> None:
    """`runKey`는 opaque 멱등키가 아니라 canonical TSID입니다 (docs `adr/0001`)."""
    with pytest.raises(ValueError):
        await _prepare(_result(), run_key=run_key)


async def test_이전_전사가_있으면_그_시작을_그대로_싣는다() -> None:
    """**렌더 범위가 아니라 스냅샷 범위입니다.**

    통합 스택에서 이것 때문에 `25..32`가 210번 연속 `409 STALE`이었습니다. 스냅샷은
    `1..24`를 실어 줬는데 렌더된 WINDOW는 300-token 절단 뒤 `10..24`뿐이라, 받는 쪽이
    렌더로 되짚으면 다른 `snapshotKey`가 나옵니다.
    """
    prepared = await _prepare(_result(), snapshot=_snapshot(context_from_sequence=1))

    assert b'"contextFromSequence":1,' in prepared.payload


async def test_이전_전사가_없으면_명시적_null을_싣는다() -> None:
    """**생략과 다릅니다.** 생략하면 받는 쪽이 렌더로 되짚습니다."""
    prepared = await _prepare(_result())

    assert b'"contextFromSequence":null,' in prepared.payload


async def test_analysis_는_payload_로_새지_않는다() -> None:
    """`analysis` 는 **진단용**이라 서버 계약이 아니다.

    강도가 `none` 이라 그 칸이 모델의 유일한 사고 자리이고, 침묵한 cycle 에서는
    그것이 곧 "왜 침묵했나" 다.  기록층은 읽어야 하고 서버는 몰라야 한다 —
    한번 payload 에 실리면 빼는 것이 계약 변경이 된다.
    """
    from dataclasses import replace

    result = replace(_all_result(), analysis="이 batch 는 잡담이라 남길 명제가 없다")
    prepared = await _prepare(result)
    body = cast(dict[str, object], json.loads(prepared.payload))

    assert "analysis" not in body
    assert "잡담".encode() not in prepared.payload, "본문이 어디에도 실리면 안 된다"
    # 계약이 안 바뀌었으므로 해시도 그대로여야 한다.
    assert prepared.payload_hash == (await _prepare(_all_result())).payload_hash
