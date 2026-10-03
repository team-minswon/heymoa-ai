import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

PRIVATE_EVAL_ROOT_ENV = "APP452_PRIVATE_EVAL_ROOT"
REQUIRED_APPROVAL_ROLES = frozenset({"DATA_OWNER", "PRIVACY_REVIEWER", "ONTOLOGY_OWNER"})
REQUIRED_SPLITS = frozenset({"TRAIN", "DEV", "TEST"})
REQUIRED_MEETING_TYPES = frozenset(
    {
        "BRAINSTORMING",
        "NEGOTIATION",
        "RETROSPECTIVE",
        "INTERVIEW",
        "PLANNING_STATUS",
        "OPERATIONS_INCIDENT",
    }
)
PRIVATE_ENVIRONMENT = "private-eval"


class PrivateEvalError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PrivateEvalManifest:
    purpose: str
    source_sha: str
    export_sha: str
    deidentification_version: str
    code_hash: str
    session_count: int
    segment_count: int
    splits: tuple[str, ...]
    meeting_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PrivateEvalApproval:
    manifest_sha: str
    export_sha: str
    annotation_manifest_sha: str
    expires_at: datetime
    approvers: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class PrivateSegmentRecord:
    corpus_meeting_key: str
    segment_key: str
    sequence: int
    text: str
    split: str
    meeting_type: str


@dataclass(frozen=True, slots=True)
class PrivateEvalDataset:
    root: Path
    manifest: PrivateEvalManifest
    approval: PrivateEvalApproval
    records: tuple[PrivateSegmentRecord, ...]

    def iter_export_records(self) -> Iterable[PrivateSegmentRecord]:
        return iter(self.records)


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def decode_json_object(raw: bytes, name: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise PrivateEvalError(f"{name} is not valid JSON") from None
    if not isinstance(payload, dict):
        raise PrivateEvalError(f"{name} must be an object")
    return payload


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise PrivateEvalError("duplicate JSON key")
        value[key] = item
    return value


def _object(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise PrivateEvalError(f"{key} must be an object")
    return value


def _string(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise PrivateEvalError(f"{key} must be a non-empty string")
    return value


def _integer(payload: Mapping[str, Any], key: str) -> int:
    value = payload.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise PrivateEvalError(f"{key} must be an integer")
    return value


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
