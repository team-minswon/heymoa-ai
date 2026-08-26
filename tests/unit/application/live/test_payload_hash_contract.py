import hashlib
import json
from pathlib import Path
from typing import Any, cast
from unicodedata import is_normalized

import pytest
import yaml

FIXTURE = Path("tests/fixtures/live_context/payload_hash_v1.yml")
SPEC = Path("docs/issues/APP-452-context-classifier/spec.md")


def _contract_block(kind: str) -> dict[str, Any]:
    text = SPEC.read_text(encoding="utf-8")
    for chunk in text.split("```yaml\n")[1:]:
        document = yaml.safe_load(chunk.split("\n```", 1)[0])
        if kind in document:
            return cast(dict[str, Any], document)
    raise AssertionError(f"{kind} 계약 블록이 없습니다")


def test_payload_hash_v1_golden은_canonical_bytes와_sha256을_고정한다() -> None:
    vector = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    valid = vector["valid"][0]
    source = json.loads(valid["sourceJson"])

    assert vector["schemaVersion"] == 1
    assert source["drops"][0]["rawDelta"] == {"e\u0301": "Cafe\u0301"}
    assert not is_normalized("NFC", next(iter(source["drops"][0]["rawDelta"])))

    canonical = bytes.fromhex(valid["canonicalUtf8Hex"])
    assert canonical.decode("utf-8") == valid["canonicalJson"]
    assert "payloadHash" not in json.loads(valid["canonicalJson"])
    assert hashlib.sha256(canonical).hexdigest() == valid["sha256"]


def test_payload_hash_v1_golden은_fail_closed_거부범주를_고정한다() -> None:
    vector = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))

    assert {case["reason"] for case in vector["invalid"]} == {
        "DUPLICATE_KEY",
        "NFC_KEY_COLLISION",
        "NON_FINITE_NUMBER",
        "NON_JCS_NUMBER",
        "INVALID_TIMESTAMP",
    }


def test_apply_v1은_여섯_delta와_tsid_run_key를_고정한다() -> None:
    schemas = _contract_block("openapi")["components"]["schemas"]
    resolved = schemas["ResolvedDelta"]
    request = schemas["ClassificationApplyRequest"]

    assert set(resolved["discriminator"]["mapping"]) == {
        "CREATE",
        "AMEND",
        "CORRECT",
        "RETRACT",
        "RESOLVE",
        "REAFFIRM",
    }
    assert request["properties"]["schemaVersion"] == {"type": "integer", "enum": [1]}
    assert "schemaVersion" in request["required"]
    # opaque 가 아니라 canonical TSID 입니다 — 형식은 `Tsid` 하나가 갖습니다.
    assert schemas["RunKey"]["allOf"] == [{"$ref": "#/components/schemas/Tsid"}]


CONTEXT_VECTORS = (
    "context-from-sequence-number",
    "context-from-sequence-null",
    "legacy-context-from-sequence-omission",
)


def _valid(case_id: str) -> dict[str, Any]:
    vector = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    return next(case for case in vector["valid"] if case["id"] == case_id)


def test_context_from_sequence는_숫자와_명시적_null과_생략이_서로_다른_hash다() -> None:
    """**셋을 같게 하면 재전송이 다른 것이 됩니다.**

    옛 producer가 안 보낸 payload를 `null`로 채워 넣으면 hash가 바뀌고, 같은 runKey의
    재전송이 다른 payload로 보입니다.
    """
    hashes = {
        _valid(case)["sha256"]
        for case in (
            "context-from-sequence-number",
            "context-from-sequence-null",
            "legacy-context-from-sequence-omission",
        )
    }

    assert len(hashes) == 3


def test_생략된_payload는_raw에_field가_없는_채로_hash한다() -> None:
    case = _valid("legacy-context-from-sequence-omission")

    assert "contextFromSequence" not in json.loads(case["canonicalJson"])


@pytest.mark.parametrize(
    "case_id",
    (
        "context-from-sequence-number",
        "context-from-sequence-null",
        "legacy-context-from-sequence-omission",
    ),
)
def test_context_from_sequence_golden의_bytes와_sha256이_맞는다(case_id: str) -> None:
    case = _valid(case_id)
    canonical = bytes.fromhex(case["canonicalUtf8Hex"])

    assert canonical.decode("utf-8") == case["canonicalJson"]
    assert hashlib.sha256(canonical).hexdigest() == case["sha256"]
