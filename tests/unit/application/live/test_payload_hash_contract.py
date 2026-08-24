import hashlib
import json
from pathlib import Path
from typing import Any, cast
from unicodedata import is_normalized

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


def test_apply_v1은_여섯_delta와_opaque_run_key를_고정한다() -> None:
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
    assert schemas["RunKey"]["pattern"] == "^[A-Za-z0-9_-]{1,64}$"
