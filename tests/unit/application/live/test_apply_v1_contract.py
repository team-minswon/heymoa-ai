from pathlib import Path
from typing import Any, cast

import yaml

SPEC = Path("docs/issues/APP-452-context-classifier/spec.md")


def _contract_block(kind: str) -> dict[str, Any]:
    text = SPEC.read_text(encoding="utf-8")
    for chunk in text.split("```yaml\n")[1:]:
        document = yaml.safe_load(chunk.split("\n```", 1)[0])
        if kind in document:
            return cast(dict[str, Any], document)
    raise AssertionError(f"{kind} 계약 블록이 없습니다")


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
