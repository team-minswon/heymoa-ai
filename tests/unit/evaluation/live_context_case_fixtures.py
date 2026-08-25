import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from tests.evaluation.live_context.cases import (
    ANNOTATED_CASES_FILE,
    ANNOTATED_MANIFEST_FILE,
    CODEX_LABELS_FILE,
    HUMAN_LABELS_FILE,
)
from tests.evaluation.live_context.private_contract import (
    PrivateEvalApproval,
    PrivateEvalDataset,
    PrivateEvalManifest,
    PrivateSegmentRecord,
)
from tests.unit.evaluation.live_context_case_values import (
    non_durable_unit as _non_durable_unit,
)
from tests.unit.evaluation.live_context_case_values import phenomena as _phenomena
from tests.unit.evaluation.live_context_case_values import question_set as _question_set
from tests.unit.evaluation.live_context_case_values import snapshot as _snapshot
from tests.unit.evaluation.live_context_case_values import (
    unsupported_unit as _unsupported_unit,
)


def private_dataset(root: Path) -> PrivateEvalDataset:
    export_sha = "a" * 64
    manifest = PrivateEvalManifest(
        purpose="APP-452 private live_context eval",
        source_sha="b" * 64,
        export_sha=export_sha,
        deidentification_version="v1",
        code_hash="c" * 64,
        session_count=88,
        segment_count=11240,
        splits=("TRAIN", "DEV", "TEST"),
        meeting_types=(
            "BRAINSTORMING",
            "NEGOTIATION",
            "RETROSPECTIVE",
            "INTERVIEW",
            "PLANNING_STATUS",
            "OPERATIONS_INCIDENT",
        ),
    )
    approval = PrivateEvalApproval(
        manifest_sha="d" * 64,
        export_sha=export_sha,
        annotation_manifest_sha=_annotation_sha(root),
        expires_at=datetime(2027, 1, 1, tzinfo=UTC),
        approvers={},
    )
    record = PrivateSegmentRecord(
        corpus_meeting_key="M0001",
        segment_key="S00001",
        sequence=1,
        text="비식별 발화",
        split="TEST",
        meeting_type="BRAINSTORMING",
    )
    return PrivateEvalDataset(root, manifest, approval, (record,))


def approve_annotation(dataset: PrivateEvalDataset) -> PrivateEvalDataset:
    approval = replace(dataset.approval, annotation_manifest_sha=_annotation_sha(dataset.root))
    return replace(dataset, approval=approval)


def case_row() -> dict[str, object]:
    semantic_units = [_unsupported_unit(index, phenomenon) for index, phenomenon in _phenomena()]
    semantic_units.append(_non_durable_unit())
    questions = [_question_set()]
    labels = {"semanticUnits": semantic_units, "questionAnswerSets": questions}
    human_label = label_row()
    codex_label = label_row()
    return {
        "caseId": "case-1",
        "corpusMeetingKey": "M0001",
        "split": "TEST",
        "meetingType": "BRAINSTORMING",
        "snapshot": _snapshot(),
        "semanticUnits": semantic_units,
        "questionAnswerSets": questions,
        "annotation": {
            "classifierModel": "gpt-5.6-luna",
            "classifierEffort": "low",
            "classifierPromptVersion": "sha256:" + "3" * 64,
            "classifierPromptSha256": "3" * 64,
            "classifierInputSha256": "4" * 64,
            "classifierOutputSha256": "5" * 64,
            "humanLabelSha256": sha(canonical(human_label)),
            "codexLabelSha256": sha(canonical(codex_label)),
            "adjudicatedLabelSha256": sha(canonical(labels)),
            "adjudicator": "human-reviewer",
            "reasonCode": "DISAGREEMENT_RESOLVED",
        },
    }


def annotation_manifest(raw: bytes, human_raw: bytes, codex_raw: bytes) -> dict[str, object]:
    kinds = ["AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"]
    meeting_types = [
        "BRAINSTORMING",
        "NEGOTIATION",
        "RETROSPECTIVE",
        "INTERVIEW",
        "PLANNING_STATUS",
        "OPERATIONS_INCIDENT",
    ]
    return {
        "schemaVersion": "app452.live-context-cases.v1",
        "casesFile": ANNOTATED_CASES_FILE,
        "casesSha256": sha(raw),
        "sourceExportSha256": "a" * 64,
        "rawLabels": {
            "human": {"file": HUMAN_LABELS_FILE, "sha256": sha(human_raw)},
            "codex": {"file": CODEX_LABELS_FILE, "sha256": sha(codex_raw)},
        },
        "pins": {
            "modelVersion": "gpt-5.6-luna/low",
            "promptVersion": "sha256:" + "3" * 64,
            "tokenizerVersion": "tiktoken:0.13.0:o200k_base",
            "shortlistVersion": "v1",
        },
        "annotation": {
            "codexModel": "gpt-5.6-sol",
            "codexEffort": "high",
            "durabilityAlpha": 1.0,
            "phenomenonAlpha": dict.fromkeys((item[1] for item in _phenomena()), 1.0),
            "targetRelationAlpha": 1.0,
            "outcomeAlpha": 1.0,
        },
        "minimumSliceSamples": {
            "kind": dict.fromkeys(kinds, 1),
            "meetingType": dict.fromkeys(meeting_types, 1),
        },
    }


def label_row() -> dict[str, object]:
    items: list[dict[str, object]] = [
        {
            "itemId": f"U{index:04d}",
            "durability": "DURABLE",
            "phenomenon": phenomenon,
            "targetRelation": "TARGETED",
            "outcome": "OPEN",
        }
        for index, phenomenon in _phenomena()
    ]
    items.extend(
        (
            {
                "itemId": "U0006",
                "durability": "NON_DURABLE",
                "phenomenon": None,
                "targetRelation": "NONE",
                "outcome": "NONE",
            },
            {
                "itemId": "Q0001",
                "durability": "DURABLE",
                "phenomenon": None,
                "targetRelation": "TARGETED",
                "outcome": "RESOLVED",
            },
        )
    )
    return {"caseId": "case-1", "items": items}


def write_annotation_artifacts(root: Path, row: dict[str, object]) -> None:
    raw = jsonl(row)
    human_raw = jsonl(label_row())
    codex_raw = jsonl(label_row())
    write_raw_artifacts(root, raw, human_raw, codex_raw)
    write_json(root / ANNOTATED_MANIFEST_FILE, annotation_manifest(raw, human_raw, codex_raw))


def write_raw_artifacts(root: Path, raw: bytes, human_raw: bytes, codex_raw: bytes) -> None:
    (root / ANNOTATED_CASES_FILE).write_bytes(raw)
    (root / HUMAN_LABELS_FILE).write_bytes(human_raw)
    (root / CODEX_LABELS_FILE).write_bytes(codex_raw)


def refresh_adjudicated_hash(row: dict[str, object]) -> None:
    labels = {
        "semanticUnits": row["semanticUnits"],
        "questionAnswerSets": row["questionAnswerSets"],
    }
    row["annotation"]["adjudicatedLabelSha256"] = sha(canonical(labels))  # type: ignore[index]


def jsonl(payload: dict[str, object]) -> bytes:
    return canonical(payload) + b"\n"


def canonical(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.write_bytes(canonical(payload))


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _annotation_sha(root: Path) -> str:
    path = root / ANNOTATED_MANIFEST_FILE
    return sha(path.read_bytes()) if path.is_file() else "0" * 64
