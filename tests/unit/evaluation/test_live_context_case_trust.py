import copy
from pathlib import Path
from typing import Any, cast

import pytest

from tests.evaluation.live_context.cases import ANNOTATED_MANIFEST_FILE, load_annotated_cases
from tests.evaluation.live_context.private_contract import PrivateEvalError
from tests.unit.evaluation.live_context_case_fixtures import (
    annotation_manifest as _annotation_manifest,
)
from tests.unit.evaluation.live_context_case_fixtures import case_row as _case_row
from tests.unit.evaluation.live_context_case_fixtures import jsonl as _jsonl
from tests.unit.evaluation.live_context_case_fixtures import label_row as _label_row
from tests.unit.evaluation.live_context_case_fixtures import (
    private_dataset as _private_dataset,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    refresh_adjudicated_hash as _refresh_adjudicated_hash,
)
from tests.unit.evaluation.live_context_case_fixtures import (
    write_annotation_artifacts as _write_annotation_artifacts,
)
from tests.unit.evaluation.live_context_case_fixtures import write_json as _write_json


def test_annotation_manifest는_세사람의_승인_sha에_고정되어야_한다(tmp_path: Path) -> None:
    dataset = _private_dataset(tmp_path)
    _write_annotation_artifacts(tmp_path, _case_row())

    with pytest.raises(PrivateEvalError, match="annotationManifestSha"):
        load_annotated_cases(dataset)


def test_human과_codex는_서로_다른_raw_label_file이어야_한다(tmp_path: Path) -> None:
    row = _case_row()
    _write_annotation_artifacts(tmp_path, row)
    path = tmp_path / ANNOTATED_MANIFEST_FILE
    manifest = _annotation_manifest(_jsonl(row), _jsonl(_label_row()), _jsonl(_label_row()))
    raw_labels = cast(dict[str, Any], manifest["rawLabels"])
    raw_labels["codex"] = raw_labels["human"]
    _write_json(path, manifest)

    with pytest.raises(PrivateEvalError, match="distinct raw label files"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_resolve_required_result는_supported여야_한다(tmp_path: Path) -> None:
    row = _case_row()
    questions = cast(list[dict[str, Any]], row["questionAnswerSets"])
    required = cast(list[dict[str, object]], questions[0]["requiredResults"])[0]
    required.update({"support": "UNSUPPORTED_V1", "phenomenon": "DISSENT"})
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)

    with pytest.raises(PrivateEvalError, match="RESOLVE result support mismatch"):
        load_annotated_cases(_private_dataset(tmp_path))


def test_question_target은_case안에서_한번만_평가해야_한다(tmp_path: Path) -> None:
    row = _case_row()
    questions = cast(list[dict[str, Any]], row["questionAnswerSets"])
    questions.append(copy.deepcopy(questions[0]))
    _refresh_adjudicated_hash(row)
    _write_annotation_artifacts(tmp_path, row)

    with pytest.raises(PrivateEvalError, match="duplicate Question target"):
        load_annotated_cases(_private_dataset(tmp_path))
