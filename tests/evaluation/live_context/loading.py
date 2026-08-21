import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from tests.evaluation.live_context.private_contract import (
    PRIVATE_EVAL_ROOT_ENV,
    PrivateEvalDataset,
    PrivateEvalError,
    parse_approval,
    parse_manifest,
    sha256_bytes,
    validate_approval,
    validate_private_runtime,
)
from tests.evaluation.live_context.private_records import load_verified_records, require_direct_file

__all__ = [
    "CaseIdentity",
    "PrivateEvalError",
    "Split",
    "load_private_eval_dataset",
    "validate_meeting_disjoint",
]


class Split(StrEnum):
    TRAIN = "TRAIN"
    DEV = "DEV"
    TEST = "TEST"


@dataclass(frozen=True, slots=True)
class CaseIdentity:
    corpus_meeting_key: str
    split: Split


def validate_meeting_disjoint(cases: Iterable[CaseIdentity]) -> tuple[CaseIdentity, ...]:
    """같은 회의가 둘 이상의 split에 들어가면 실패합니다."""
    loaded = tuple(cases)
    split_by_meeting: dict[str, Split] = {}
    for case in loaded:
        previous = split_by_meeting.setdefault(case.corpus_meeting_key, case.split)
        if previous is not case.split:
            raise ValueError(f"meeting-disjoint split을 위반했습니다: {case.corpus_meeting_key}")
    return loaded


def load_private_eval_dataset(
    *,
    root: Path | None = None,
    now: datetime | None = None,
) -> PrivateEvalDataset:
    validate_private_runtime(os.environ)
    resolved_root = _resolve_root(root)
    manifest_path = resolved_root / "manifest.json"
    approval_path = resolved_root / "approval.json"
    export_path = resolved_root / "export.jsonl"
    for path in (manifest_path, approval_path):
        require_direct_file(resolved_root, path)

    manifest_raw = manifest_path.read_bytes()
    manifest = parse_manifest(manifest_raw)
    approval_raw = approval_path.read_bytes()
    approval = parse_approval(approval_raw)
    validate_approval(
        manifest,
        approval,
        manifest_sha=sha256_bytes(manifest_raw),
        now=now or datetime.now(UTC),
    )

    require_direct_file(resolved_root, export_path)
    records = load_verified_records(export_path, manifest)
    return PrivateEvalDataset(resolved_root, manifest, approval, records)


def _resolve_root(root: Path | None) -> Path:
    if root is not None:
        return root
    raw = os.environ.get(PRIVATE_EVAL_ROOT_ENV)
    if not raw:
        raise PrivateEvalError(f"{PRIVATE_EVAL_ROOT_ENV} is required")
    return Path(raw)
