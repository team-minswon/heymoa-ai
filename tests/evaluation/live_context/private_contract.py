import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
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


def parse_manifest(raw: bytes) -> PrivateEvalManifest:
    payload = _json_object(raw, "manifest.json")
    purpose = _string(payload, "purpose")
    _expect(purpose == "APP-452 private live_context eval", "purpose mismatch")
    _expect(payload.get("redistributable") is False, "redistributable must be false")
    source_sha = _sha_field(payload, "source")
    export_sha = _sha_field(payload, "export")
    version = _string(payload, "deidentificationVersion")
    code_hash = _hex_sha(_string(payload, "codeHash"), "codeHash")
    counts = _object(payload, "counts")
    sessions = _integer(counts, "sessions")
    segments = _integer(counts, "segments")
    _expect(sessions == 88, "session count must be 88")
    _expect(segments == 11240, "segment count must be 11240")
    splits = _string_tuple(payload, "splits")
    _expect(frozenset(splits) == REQUIRED_SPLITS, "splits must be TRAIN/DEV/TEST")
    meeting_types = _string_tuple(payload, "meetingTypes")
    _expect(
        frozenset(meeting_types) == REQUIRED_MEETING_TYPES,
        "meetingTypes must match the fixed six types",
    )
    _expect(_string(payload, "processor") == "OPENAI_CODEX_SDK", "processor mismatch")
    _expect(_object(payload, "langfuse").get("enabled") is False, "Langfuse must be disabled")
    _expect(_integer(payload, "unresolvedFindings") == 0, "unresolvedFindings must be 0")
    return PrivateEvalManifest(
        purpose,
        source_sha,
        export_sha,
        version,
        code_hash,
        sessions,
        segments,
        splits,
        meeting_types,
    )


def parse_approval(raw: bytes) -> PrivateEvalApproval:
    payload = _json_object(raw, "approval.json")
    roles = payload.get("roles")
    if not isinstance(roles, list):
        raise PrivateEvalError("approval roles must be a list")
    approvers: dict[str, str] = {}
    for item in roles:
        if not isinstance(item, dict):
            raise PrivateEvalError("approval role must be an object")
        role = _string(item, "role")
        approved_by = _string(item, "approvedBy")
        _expect(item.get("actorType") == "HUMAN", "approval actorType must be HUMAN")
        _expect(role not in approvers, "approval role must be unique")
        approvers[role] = approved_by
    _expect(frozenset(approvers) == REQUIRED_APPROVAL_ROLES, "approval roles mismatch")
    _expect(len(set(approvers.values())) == 3, "approval requires three distinct people")
    expires_at = _parse_datetime(_string(payload, "expiresAt"))
    return PrivateEvalApproval(
        _hex_sha(_string(payload, "manifestSha"), "manifestSha"),
        _hex_sha(_string(payload, "exportSha"), "exportSha"),
        _hex_sha(_string(payload, "annotationManifestSha"), "annotationManifestSha"),
        expires_at,
        MappingProxyType(approvers),
    )


def validate_approval(
    manifest: PrivateEvalManifest,
    approval: PrivateEvalApproval,
    *,
    manifest_sha: str,
    now: datetime,
) -> None:
    _expect(approval.manifest_sha == manifest_sha, "manifestSha mismatch")
    _expect(approval.export_sha == manifest.export_sha, "approval exportSha mismatch")
    _expect(approval.expires_at > now, "approval expired")


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def validate_private_runtime(environment: Mapping[str, str]) -> None:
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        _expect(environment.get(key) == "", f"{key} must be explicitly blank")
    _expect(
        environment.get("LANGFUSE_ENVIRONMENT") == PRIVATE_ENVIRONMENT,
        "LANGFUSE_ENVIRONMENT must be private-eval",
    )
    for key in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"):
        _expect(environment.get(key, "").lower() not in {"1", "true"}, f"{key} must be disabled")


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


def _json_object(raw: bytes, name: str) -> dict[str, Any]:
    return decode_json_object(raw, name)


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


def _string_tuple(payload: Mapping[str, Any], key: str) -> tuple[str, ...]:
    value = payload.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise PrivateEvalError(f"{key} must be a non-empty string list")
    return tuple(value)


def _sha_field(payload: Mapping[str, Any], key: str) -> str:
    return _hex_sha(_string(_object(payload, key), "sha256"), f"{key}.sha256")


def _hex_sha(value: str, name: str) -> str:
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise PrivateEvalError(f"{name} must be lowercase SHA-256")
    return value


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise PrivateEvalError("expiresAt must include timezone")
    return parsed


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
