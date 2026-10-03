import re
from pathlib import Path
from typing import Any

from tests.evaluation.live_context.private_contract import (
    PrivateEvalError,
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
