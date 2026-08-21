from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.evaluation.live_context.loading import (
    PrivateEvalError,
    load_private_eval_dataset,
)
from tests.evaluation.live_context.private_contract import validate_private_runtime

ROOT_ENV = "APP452_PRIVATE_EVAL_ROOT"


def test_private_eval_root는_env에서만_읽는다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ROOT_ENV, raising=False)

    with pytest.raises(PrivateEvalError, match=ROOT_ENV):
        load_private_eval_dataset()


def test_private_runtime은_langfuse가_명시적으로_꺼져야_한다() -> None:
    valid = {
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
        "LANGFUSE_ENVIRONMENT": "private-eval",
    }

    validate_private_runtime(valid)

    for key, value in (
        ("LANGFUSE_PUBLIC_KEY", "present"),
        ("LANGFUSE_SECRET_KEY", "present"),
        ("LANGFUSE_ENVIRONMENT", "eval"),
        ("LANGCHAIN_TRACING_V2", "true"),
        ("LANGSMITH_TRACING", "1"),
    ):
        with pytest.raises(PrivateEvalError):
            validate_private_runtime(valid | {key: value})


def test_manifest와_approval_검증_전에는_export를_열지_않는다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    manifest = _manifest(export_sha=_sha(b"missing export"))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha="bad-manifest-sha", export_sha=manifest["export"]["sha256"]),
    )

    with pytest.raises(PrivateEvalError, match="manifestSha"):
        load_private_eval_dataset(root=root, now=_now())


def test_manifest_필수_계약을_fail_closed로_검증한다(tmp_path: Path) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a","split":"TRAIN"}\n'
    manifest = _manifest(export_sha=_sha(export)) | {"unresolvedFindings": 1}
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)

    with pytest.raises(PrivateEvalError, match="unresolvedFindings"):
        load_private_eval_dataset(root=root, now=_now())


def test_approval은_세_역할과_만료를_검증한다(tmp_path: Path) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a","split":"TRAIN"}\n'
    manifest = _manifest(export_sha=_sha(export))
    approval = _approval(
        manifest_sha=_json_sha(manifest),
        export_sha=manifest["export"]["sha256"],
        expires_at=(_now() - timedelta(days=1)).isoformat(),
    )
    _write_json(root / "manifest.json", manifest)
    _write_json(root / "approval.json", approval)
    (root / "export.jsonl").write_bytes(export)

    with pytest.raises(PrivateEvalError, match="expired"):
        load_private_eval_dataset(root=root, now=_now())


def test_export_sha까지_맞아야_dataset을_반환하고_iterator가_records를_읽는다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    export = (
        b'{"corpusMeetingKey":"meeting-a","split":"TRAIN","meetingType":"PLANNING"}\n'
        b'{"corpusMeetingKey":"meeting-b","split":"TEST","meetingType":"RETRO"}\n'
    )
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)

    dataset = load_private_eval_dataset(root=root, now=_now())

    assert dataset.manifest.session_count == 88
    assert dataset.manifest.segment_count == 11240
    assert [record["corpusMeetingKey"] for record in dataset.iter_export_records()] == [
        "meeting-a",
        "meeting-b",
    ]


def test_export_sha는_전체_read_bytes없이_streaming으로_검증한다(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a","split":"TRAIN","meetingType":"PLANNING"}\n'
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    original_read_bytes = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        if path.name == "export.jsonl":
            raise AssertionError("export.jsonl must be hashed by streaming")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)

    dataset = load_private_eval_dataset(root=root, now=_now())

    assert list(dataset.iter_export_records()) == [
        {"corpusMeetingKey": "meeting-a", "split": "TRAIN", "meetingType": "PLANNING"}
    ]


def test_export_iterator에서만_production_id와_tsid_내용을_거부한다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    export = (
        b'{"corpusMeetingKey":"meeting-a","split":"TRAIN","meetingType":"PLANNING"}\n'
        b'{"corpusMeetingKey":"meeting-b","noteId":"0K9GVJT2C4Q2B"}\n'
    )
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    dataset = load_private_eval_dataset(root=root, now=_now())

    with pytest.raises(PrivateEvalError, match="production identifier"):
        list(dataset.iter_export_records())


def test_export_json_오류는_원문을_출력하지_않는다(tmp_path: Path) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a"}\nprivate transcript raw'
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    dataset = load_private_eval_dataset(root=root, now=_now())

    with pytest.raises(PrivateEvalError) as exc:
        list(dataset.iter_export_records())

    assert "not valid JSON" in str(exc.value)
    assert "private transcript raw" not in str(exc.value)


def _manifest(*, export_sha: str) -> dict[str, Any]:
    return {
        "purpose": "APP-452 private live_context eval",
        "redistributable": False,
        "source": {"sha256": _sha(b"source")},
        "export": {"sha256": export_sha},
        "deidentificationVersion": "v1",
        "codeHash": _sha(b"deidentification-code"),
        "counts": {"sessions": 88, "segments": 11240},
        "splits": ["TRAIN", "DEV", "TEST"],
        "meetingTypes": [
            "PLANNING",
            "RETRO",
            "DECISION_REVIEW",
            "INCIDENT",
            "CUSTOMER",
            "ONE_ON_ONE",
        ],
        "processor": "OPENAI_CODEX_SDK",
        "langfuse": {"enabled": False},
        "unresolvedFindings": 0,
    }


def _approval(
    *,
    manifest_sha: str,
    export_sha: str,
    expires_at: str | None = None,
) -> dict[str, Any]:
    return {
        "manifestSha": manifest_sha,
        "exportSha": export_sha,
        "expiresAt": expires_at or (_now() + timedelta(days=1)).isoformat(),
        "roles": [
            {"role": "DATA_OWNER", "approvedBy": "data-owner", "actorType": "HUMAN"},
            {
                "role": "PRIVACY_REVIEWER",
                "approvedBy": "privacy-reviewer",
                "actorType": "HUMAN",
            },
            {
                "role": "ONTOLOGY_OWNER",
                "approvedBy": "ontology-owner",
                "actorType": "HUMAN",
            },
        ],
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")


def _json_sha(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True).encode()
    return _sha(raw)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _now() -> datetime:
    return datetime(2026, 8, 22, 12, 0, tzinfo=UTC)
