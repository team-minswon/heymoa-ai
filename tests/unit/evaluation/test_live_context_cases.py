from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from heymoa.application.dto.live_context import validate_snapshot
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.evaluation.live_context.cases import (
    ANNOTATED_MANIFEST_FILE,
    HUMAN_LABELS_FILE,
    AnnotatedCaseSet,
    load_annotated_cases,
)
from tests.evaluation.live_context.private_contract import PrivateEvalError
from tests.unit.evaluation.live_context_case_fixtures import (
    annotation_manifest as _annotation_manifest,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    approve_annotation as _approve_annotation,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    canonical as _canonical,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    case_row as _case_row,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    jsonl as _jsonl,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    label_row as _label_row,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    private_dataset as _private_dataset,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    refresh_adjudicated_hash as _refresh_adjudicated_hash,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    sha as _sha,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    write_annotation_artifacts as _write_annotation_artifacts,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    write_json as _write_json,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    write_raw_artifacts as _write_raw_artifacts,
)


def test_annotation_artifact가_없으면_skip하지_않고_실패한다(tmp_path: Path) -> None:
    with pytest.raises(PrivateEvalError, match="required private artifact"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_versioned_annotation_artifact를_snapshot과_expected_unit으로_읽는다(
    tmp_path: Path,
) -> None:
    dataset = _private_dataset(tmp_path)
    row = _case_row()
    _write_annotation_artifacts(tmp_path, row)
    dataset = _approve_annotation(dataset)

    loaded = load_annotated_cases(dataset)

    assert isinstance(loaded, AnnotatedCaseSet)
    assert loaded.pins.model_version == "gpt-5.6-luna/low"
    assert loaded.protocol.kind_minimums["ISSUE"] == 1
    assert loaded.protocol.meeting_type_sessions["BRAINSTORMING"] == 1
    assert loaded.protocol.phenomenon_positives["DISSENT"] == 1
    assert loaded.cases[0].identity.corpus_meeting_key == "M0001"
    assert loaded.cases[0].snapshot.batch[0].text == "비식별 발화"
    assert loaded.cases[0].snapshot.note_id.to_string().startswith(tuple("0123456789ABCDEF"))
    assert {unit.phenomenon for unit in loaded.cases[0].expected_units} >= {"DISSENT"}
    assert loaded.cases[0].question_answer_sets[0].required_results[0].content_any == (("결제",),)
    validate_snapshot(loaded.cases[0].snapshot, TiktokenCodec())


def test_annotation_artifact는_export_sha와_자기_sha를_검증한다(tmp_path: Path) -> None:
    dataset = _private_dataset(tmp_path)
    raw = _jsonl(_case_row())
    human_raw = _jsonl(_label_row())
    codex_raw = _jsonl(_label_row())
    _write_raw_artifacts(tmp_path, raw, human_raw, codex_raw)
    manifest = _annotation_manifest(raw, human_raw, codex_raw)
    manifest["sourceExportSha256"] = "f" * 64
    _write_json(tmp_path / ANNOTATED_MANIFEST_FILE, manifest)
    dataset = _approve_annotation(dataset)

    with pytest.raises(PrivateEvalError, match="sourceExportSha256"):
        load_annotated_cases(dataset)


def test_annotation_case는_declared_meeting과_segment가_다르면_거부한다(
    tmp_path: Path,
) -> None:
    dataset = _private_dataset(tmp_path)
    row = _case_row()
    row["corpusMeetingKey"] = "M0002"
    _write_annotation_artifacts(tmp_path, row)
    dataset = _approve_annotation(dataset)

    with pytest.raises(PrivateEvalError, match="segment.*meeting"):
        load_annotated_cases(dataset)


def test_annotation_case는_batch별_model_prompt_io_label_provenance를_모두_요구한다(
    tmp_path: Path,
) -> None:
    dataset = _private_dataset(tmp_path)
    row = _case_row()
    del cast(dict[str, object], row["annotation"])["classifierInputSha256"]
    _write_annotation_artifacts(tmp_path, row)
    dataset = _approve_annotation(dataset)

    with pytest.raises(PrivateEvalError, match="case annotation schema"):
        load_annotated_cases(dataset)


def test_manifest_alpha는_두_raw_label에서_재계산한_값과_같아야_한다(
    tmp_path: Path,
) -> None:
    row = _case_row()
    raw = _jsonl(row)
    human_raw = _jsonl(_label_row())
    codex = _label_row()
    codex_items = cast(list[dict[str, object]], codex["items"])
    codex_items[0]["durability"] = "NON_DURABLE"
    codex_items[0]["phenomenon"] = None
    codex_raw = _jsonl(codex)
    cast(dict[str, object], row["annotation"])["codexLabelSha256"] = _sha(_canonical(codex))
    raw = _jsonl(row)
    _write_raw_artifacts(tmp_path, raw, human_raw, codex_raw)
    manifest = _annotation_manifest(raw, human_raw, codex_raw)
    _write_json(tmp_path / ANNOTATED_MANIFEST_FILE, manifest)

    with pytest.raises(PrivateEvalError, match="durabilityAlpha mismatch"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_target_operation의_expected_kind는_snapshot_candidate_kind와_같아야_한다(
    tmp_path: Path,
) -> None:
    row = _case_row()
    unit = cast(list[dict[str, object]], row["semanticUnits"])[0]
    unit.update(
        {
            "support": "SUPPORTED",
            "phenomenon": None,
            "expectedOperation": "AMEND",
            "expectedKind": "ISSUE",
            "expectedTargetOrdinal": 1,
        }
    )
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)

    with pytest.raises(PrivateEvalError, match="target kind mismatch"):
        load_annotated_cases(_private_dataset(tmp_path))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("expectedOperation", "UPSERT", "expectedOperation mismatch"),
        ("forbiddenOperations", ["UPSERT"], "forbiddenOperations mismatch"),
        ("forbiddenKinds", ["PROPOSAL"], "forbiddenKinds mismatch"),
        ("evidenceLines", [99], "evidence line mismatch"),
        ("expectedTargetOrdinal", 99, "target ordinal mismatch"),
    ],
)
def test_expected_unit은_model_snapshot_contract_밖의_literal을_거부한다(
    tmp_path: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    row = _case_row()
    questions = cast(list[dict[str, Any]], row["questionAnswerSets"])
    unit = cast(list[dict[str, object]], questions[0]["requiredResults"])[0]
    unit[field] = value
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)

    with pytest.raises(PrivateEvalError, match=message):
        load_annotated_cases(_private_dataset(tmp_path))


def test_private_annotation_artifact_symlink는_거부한다(tmp_path: Path) -> None:
    row = _case_row()
    _write_annotation_artifacts(tmp_path, row)
    label_path = tmp_path / HUMAN_LABELS_FILE
    external = tmp_path.parent / f"{tmp_path.name}-outside-human-labels.jsonl"
    external.write_bytes(label_path.read_bytes())
    label_path.unlink()
    label_path.symlink_to(external)

    with pytest.raises(PrivateEvalError, match="symlink"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_raw_label_item은_adjudicated_unit_id를_exact_coverage해야_한다(
    tmp_path: Path,
) -> None:
    row = _case_row()
    human = _label_row()
    codex = _label_row()
    cast(list[dict[str, object]], human["items"])[0]["itemId"] = "UNRELATED"
    cast(list[dict[str, object]], codex["items"])[0]["itemId"] = "UNRELATED"
    human_raw = _jsonl(human)
    codex_raw = _jsonl(codex)
    annotation = cast(dict[str, object], row["annotation"])
    annotation["humanLabelSha256"] = _sha(_canonical(human))
    annotation["codexLabelSha256"] = _sha(_canonical(codex))
    raw = _jsonl(row)
    _write_raw_artifacts(tmp_path, raw, human_raw, codex_raw)
    _write_json(tmp_path / ANNOTATED_MANIFEST_FILE, _annotation_manifest(raw, human_raw, codex_raw))

    with pytest.raises(PrivateEvalError, match="raw label/adjudicated unit coverage"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_semantic_evidence는_window가_아니라_batch_line이어야_한다(tmp_path: Path) -> None:
    dataset = _private_dataset(tmp_path)
    first = dataset.records[0]
    second = replace(first, segment_key="S00002", sequence=2, text="현재 발화")
    dataset = replace(dataset, records=(first, second))
    row = _case_row()
    snapshot = cast(dict[str, object], row["snapshot"])
    snapshot.update(
        {
            "maxSequence": 2,
            "fromSequence": 2,
            "toSequence": 2,
            "batchSegmentKeys": ["S00002"],
            "beforeSegmentKeys": ["S00001"],
        }
    )
    for unit in cast(list[dict[str, object]], row["semanticUnits"]):
        unit["evidenceLines"] = [2]
    questions = cast(list[dict[str, Any]], row["questionAnswerSets"])
    required = cast(list[dict[str, object]], questions[0]["requiredResults"])[0]
    required["evidenceLines"] = [1]
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)
    dataset = _approve_annotation(dataset)

    with pytest.raises(PrivateEvalError, match="BATCH evidence line mismatch"):
        load_annotated_cases(dataset)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("expectedKind", "QUESTION", "RESOLVE result kind mismatch"),
        ("contentAny", [], "RESOLVE result contentAny mismatch"),
    ],
)
def test_resolve_required_result는_self_contained_supported_result여야_한다(
    tmp_path: Path, field: str, value: object, message: str
) -> None:
    row = _case_row()
    questions = cast(list[dict[str, Any]], row["questionAnswerSets"])
    required = cast(list[dict[str, object]], questions[0]["requiredResults"])[0]
    required[field] = value
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)

    with pytest.raises(PrivateEvalError, match=message):
        load_annotated_cases(_private_dataset(tmp_path))
