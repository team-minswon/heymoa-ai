import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

from tests.evaluation.live_context.private_contract import (
    PrivateEvalError,
    PrivateEvalManifest,
    PrivateSegmentRecord,
    decode_json_object,
)

PRODUCTION_ID_KEYS = frozenset(
    {
        "approvalId",
        "candidateId",
        "chatId",
        "meetingId",
        "noteId",
        "segmentId",
        "sessionId",
        "userId",
        "workspaceId",
    }
)
CORPUS_MEETING_KEY = re.compile(r"^M[0-9]{4}$")
SEGMENT_KEY = re.compile(r"^S[0-9]{5}$")
PRODUCTION_TSID = re.compile(r"(?<![0-9A-Z])[0-9A-HJKMNP-TV-Z]{13}(?![0-9A-Z])", re.IGNORECASE)


class ByteDigest(Protocol):
    def update(self, value: bytes) -> None: ...


def require_direct_file(root: Path, path: Path) -> Path:
    if path.is_symlink():
        raise PrivateEvalError(f"private artifact symlink is forbidden: {path.name}")
    if not path.is_file():
        raise PrivateEvalError(f"required private artifact is missing: {path.name}")
    try:
        resolved_root = root.resolve(strict=True)
        resolved = path.resolve(strict=True)
    except OSError:
        raise PrivateEvalError(f"private artifact path cannot be resolved: {path.name}") from None
    if resolved.parent != resolved_root:
        raise PrivateEvalError(f"private artifact must be a direct child: {path.name}")
    return resolved


def load_verified_records(
    path: Path,
    manifest: PrivateEvalManifest,
) -> tuple[PrivateSegmentRecord, ...]:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        _expect(digest.hexdigest() == manifest.export_sha, "exportSha mismatch")
        stream.seek(0)
        parsed_digest = hashlib.sha256()
        records = _parse_records(stream, manifest, parsed_digest)
        _expect(
            parsed_digest.hexdigest() == manifest.export_sha,
            "export changed after verification",
        )
    _validate_record_set(records, manifest)
    return records


def _parse_records(
    lines: Iterable[bytes],
    manifest: PrivateEvalManifest,
    digest: ByteDigest,
) -> tuple[PrivateSegmentRecord, ...]:
    records: list[PrivateSegmentRecord] = []
    for line_number, line in enumerate(lines, start=1):
        digest.update(line)
        value = decode_json_object(line, f"export line {line_number}")
        _reject_production_identifiers(value, line_number)
        records.append(_parse_record(value, line_number, manifest))
    return tuple(records)


def _parse_record(
    value: dict[str, Any],
    line_number: int,
    manifest: PrivateEvalManifest,
) -> PrivateSegmentRecord:
    expected = {
        "corpusMeetingKey",
        "segmentKey",
        "sequence",
        "text",
        "split",
        "meetingType",
    }
    _expect(value.keys() == expected, f"export line {line_number} schema mismatch")
    meeting_key = _string(value, "corpusMeetingKey")
    segment_key = _string(value, "segmentKey")
    split = _string(value, "split")
    meeting_type = _string(value, "meetingType")
    text = _string(value, "text")
    sequence = _integer(value, "sequence")
    _expect(CORPUS_MEETING_KEY.fullmatch(meeting_key) is not None, "invalid corpusMeetingKey")
    _expect(SEGMENT_KEY.fullmatch(segment_key) is not None, "invalid segmentKey")
    _expect(split in manifest.splits, "record split is not declared")
    _expect(meeting_type in manifest.meeting_types, "record meetingType is not declared")
    _expect(sequence >= 1, "record sequence must be positive")
    _expect(PRODUCTION_TSID.search(text) is None, "text contains a production TSID")
    return PrivateSegmentRecord(
        meeting_key,
        segment_key,
        sequence,
        text,
        split,
        meeting_type,
    )


def _validate_record_set(
    records: tuple[PrivateSegmentRecord, ...],
    manifest: PrivateEvalManifest,
) -> None:
    _expect(len(records) == manifest.segment_count, "actual segment count mismatch")
    meeting_keys = {record.corpus_meeting_key for record in records}
    _expect(len(meeting_keys) == manifest.session_count, "actual session count mismatch")
    _expect(len({record.segment_key for record in records}) == len(records), "duplicate segmentKey")
    split_by_meeting: dict[str, str] = {}
    type_by_meeting: dict[str, str] = {}
    sequences: dict[str, set[int]] = {}
    for record in records:
        _same_for_meeting(split_by_meeting, record.corpus_meeting_key, record.split, "split")
        _same_for_meeting(
            type_by_meeting,
            record.corpus_meeting_key,
            record.meeting_type,
            "meetingType",
        )
        seen = sequences.setdefault(record.corpus_meeting_key, set())
        _expect(record.sequence not in seen, "duplicate meeting sequence")
        seen.add(record.sequence)
    type_counts = Counter(type_by_meeting.values())
    _expect(set(split_by_meeting.values()) == set(manifest.splits), "split coverage mismatch")
    _expect(all(type_counts[item] >= 10 for item in manifest.meeting_types), "meetingType coverage")


def _same_for_meeting(
    values: dict[str, str],
    meeting_key: str,
    value: str,
    field: str,
) -> None:
    previous = values.setdefault(meeting_key, value)
    _expect(previous == value, f"meeting-disjoint {field} mismatch")


def _reject_production_identifiers(value: object, line_number: int) -> None:
    if isinstance(value, dict):
        if PRODUCTION_ID_KEYS & value.keys():
            raise PrivateEvalError(f"export line {line_number} contains a production identifier")
        for nested in value.values():
            _reject_production_identifiers(nested, line_number)
    elif isinstance(value, list):
        for nested in value:
            _reject_production_identifiers(nested, line_number)


def _string(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise PrivateEvalError(f"{key} must be a non-empty string")
    return item


def _integer(value: dict[str, Any], key: str) -> int:
    item = value.get(key)
    if not isinstance(item, int) or isinstance(item, bool):
        raise PrivateEvalError(f"{key} must be an integer")
    return item


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
