import hashlib
import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from unittest.mock import patch

from tests.evaluation.live_context.loading import load_private_eval_dataset
from tests.evaluation.live_context.private_contract import PrivateEvalDataset

PRIVATE_ENV = {
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
    "LANGFUSE_ENVIRONMENT": "private-eval",
}


def load_dataset(root: Path | None = None) -> PrivateEvalDataset:
    with patch.dict("os.environ", PRIVATE_ENV):
        return load_private_eval_dataset(root=root, now=now())


def write_private_files(root: Path, export: bytes, manifest: dict[str, Any]) -> None:
    write_json(root / "manifest.json", manifest)
    write_json(
        root / "approval.json",
        approval(manifest_sha=json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)


@lru_cache(maxsize=1)
def valid_export() -> bytes:
    meeting_types = manifest(export_sha="0" * 64)["meetingTypes"]
    if not isinstance(meeting_types, list):
        raise AssertionError("meetingTypes fixture가 list여야 합니다")
    rows: list[bytes] = []
    segment = 0
    for meeting_index in range(1, 89):
        count = 128 if meeting_index <= 64 else 127
        split = ("TRAIN", "DEV", "TEST")[(meeting_index - 1) % 3]
        meeting_type = meeting_types[(meeting_index - 1) % len(meeting_types)]
        for sequence in range(1, count + 1):
            segment += 1
            row = {
                "corpusMeetingKey": f"M{meeting_index:04d}",
                "segmentKey": f"S{segment:05d}",
                "sequence": sequence,
                "text": f"비식별 발화 {segment}",
                "split": split,
                "meetingType": meeting_type,
            }
            rows.append(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
    assert segment == 11240
    return b"\n".join(rows) + b"\n"


def manifest(*, export_sha: str) -> dict[str, Any]:
    return {
        "purpose": "APP-452 private live_context eval",
        "redistributable": False,
        "source": {"sha256": sha(b"source")},
        "export": {"sha256": export_sha},
        "deidentificationVersion": "v1",
        "codeHash": sha(b"deidentification-code"),
        "counts": {"sessions": 88, "segments": 11240},
        "splits": ["TRAIN", "DEV", "TEST"],
        "meetingTypes": [
            "BRAINSTORMING",
            "NEGOTIATION",
            "RETROSPECTIVE",
            "INTERVIEW",
            "PLANNING_STATUS",
            "OPERATIONS_INCIDENT",
        ],
        "processor": "OPENAI_CODEX_SDK",
        "langfuse": {"enabled": False},
        "unresolvedFindings": 0,
    }


def approval(
    *,
    manifest_sha: str,
    export_sha: str,
    annotation_manifest_sha: str = "0" * 64,
    expires_at: str | None = None,
) -> dict[str, Any]:
    return {
        "manifestSha": manifest_sha,
        "exportSha": export_sha,
        "annotationManifestSha": annotation_manifest_sha,
        "expiresAt": expires_at or (now() + timedelta(days=1)).isoformat(),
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


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")


def json_sha(payload: dict[str, Any]) -> str:
    return sha(json.dumps(payload, sort_keys=True).encode())


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def now() -> datetime:
    return datetime(2026, 8, 22, 12, 0, tzinfo=UTC)
