import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.evaluation.live_context._case_contract.models import PHENOMENA
from tests.evaluation.live_context.private_contract import (
    PrivateEvalError,
    decode_json_object,
    sha256_bytes,
)
from tests.evaluation.live_context.private_records import require_direct_file


@dataclass(frozen=True, slots=True)
class Agreement:
    durability: float
    phenomenon: dict[str, float]
    target_relation: float
    outcome: float
    human_case_hashes: dict[str, str]
    codex_case_hashes: dict[str, str]
    item_ids_by_case: dict[str, frozenset[str]]


@dataclass(frozen=True, slots=True)
class _Label:
    durability: str
    phenomenon: str | None
    target_relation: str
    outcome: str


def load_agreement(root: Path, spec: dict[str, Any]) -> Agreement:
    _keys(spec, {"human", "codex"}, "rawLabels")
    human_spec = _object(spec, "human")
    codex_spec = _object(spec, "codex")
    _expect(
        _string(human_spec, "file") != _string(codex_spec, "file"),
        "human/Codex must use distinct raw label files",
    )
    human, human_hashes = _load_file(root, human_spec)
    codex, codex_hashes = _load_file(root, codex_spec)
    _expect(human.keys() == codex.keys(), "human/Codex label item mismatch")
    pairs = tuple((human[key], codex[key]) for key in sorted(human))
    _expect(bool(pairs), "raw label artifact must not be empty")
    return Agreement(
        _alpha(tuple((left.durability, right.durability) for left, right in pairs)),
        {
            phenomenon: _alpha(
                tuple(
                    (str(left.phenomenon == phenomenon), str(right.phenomenon == phenomenon))
                    for left, right in pairs
                )
            )
            for phenomenon in PHENOMENA
        },
        _alpha(tuple((left.target_relation, right.target_relation) for left, right in pairs)),
        _alpha(tuple((left.outcome, right.outcome) for left, right in pairs)),
        human_hashes,
        codex_hashes,
        _items_by_case(human),
    )


def _items_by_case(labels: dict[tuple[str, str], _Label]) -> dict[str, frozenset[str]]:
    grouped: dict[str, set[str]] = {}
    for case_id, item_id in labels:
        grouped.setdefault(case_id, set()).add(item_id)
    return {case_id: frozenset(item_ids) for case_id, item_ids in grouped.items()}


def _load_file(
    root: Path, spec: dict[str, Any]
) -> tuple[dict[tuple[str, str], _Label], dict[str, str]]:
    _keys(spec, {"file", "sha256"}, "raw label file")
    filename = _string(spec, "file")
    path = root / filename
    require_direct_file(root, path)
    raw = path.read_bytes()
    _expect(_sha(spec, "sha256") == sha256_bytes(raw), f"{filename} SHA mismatch")
    labels: dict[tuple[str, str], _Label] = {}
    case_hashes: dict[str, str] = {}
    for number, line in enumerate(io.BytesIO(raw), start=1):
        if not line.strip():
            continue
        row = decode_json_object(line, f"{filename} line {number}")
        _keys(row, {"caseId", "items"}, "raw label row")
        case_id = _string(row, "caseId")
        _expect(case_id not in case_hashes, "duplicate raw label caseId")
        case_hashes[case_id] = hashlib.sha256(_canonical(row)).hexdigest()
        items = row.get("items")
        _expect(isinstance(items, list) and bool(items), "raw label items mismatch")
        assert isinstance(items, list)
        for value in items:
            item = _object_value(value, "raw label item")
            _keys(
                item,
                {"itemId", "durability", "phenomenon", "targetRelation", "outcome"},
                "raw label item",
            )
            key = (case_id, _string(item, "itemId"))
            _expect(key not in labels, "duplicate raw label itemId")
            durability = _string(item, "durability")
            _expect(durability in {"DURABLE", "NON_DURABLE"}, "durability label mismatch")
            phenomenon = item.get("phenomenon")
            _expect(phenomenon is None or phenomenon in PHENOMENA, "phenomenon label mismatch")
            _expect(
                (durability == "DURABLE") or phenomenon is None, "non-durable phenomenon mismatch"
            )
            labels[key] = _Label(
                durability,
                phenomenon,
                _string(item, "targetRelation"),
                _string(item, "outcome"),
            )
    return labels, case_hashes


def _alpha(pairs: tuple[tuple[str, str], ...]) -> float:
    total_ratings = len(pairs) * 2
    counts: dict[str, int] = {}
    disagreements = 0
    for left, right in pairs:
        disagreements += left != right
        counts[left] = counts.get(left, 0) + 1
        counts[right] = counts.get(right, 0) + 1
    observed = disagreements / len(pairs)
    expected = 1 - sum(count * (count - 1) for count in counts.values()) / (
        total_ratings * (total_ratings - 1)
    )
    _expect(expected > 0, "Krippendorff alpha has insufficient category variation")
    return 1 - observed / expected


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _keys(value: dict[str, Any], expected: set[str], name: str) -> None:
    _expect(value.keys() == expected, f"{name} schema mismatch")


def _object(value: dict[str, Any], key: str) -> dict[str, Any]:
    return _object_value(value.get(key), key)


def _object_value(value: object, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PrivateEvalError(f"{name} must be an object")
    return value


def _string(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise PrivateEvalError(f"{key} must be a non-empty string")
    return item


def _sha(value: dict[str, Any], key: str) -> str:
    item = _string(value, key)
    _expect(
        len(item) == 64 and all(char in "0123456789abcdef" for char in item),
        f"{key} must be lowercase SHA-256",
    )
    return item


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
