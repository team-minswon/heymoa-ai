import json
from pathlib import Path

import pytest

from tests.evaluation.live_context import private_records
from tests.evaluation.live_context.loading import PrivateEvalError
from tests.unit.evaluation.live_context_private_fixtures import (
    load_dataset,
    manifest,
    sha,
    valid_export,
    write_private_files,
)


def test_load뒤_export가_교체돼도_승인된_snapshot만_반환한다(tmp_path: Path) -> None:
    export = valid_export()
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    dataset = load_dataset(tmp_path)
    (tmp_path / "export.jsonl").write_text("unapproved private transcript", encoding="utf-8")

    records = tuple(dataset.iter_export_records())
    assert len(records) == 11240
    assert records[0].text == "비식별 발화 1"


def test_manifest_count는_export_실체와_대조한다(tmp_path: Path) -> None:
    export = b"\n".join(valid_export().splitlines()[:-1]) + b"\n"
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    with pytest.raises(PrivateEvalError, match="actual segment count"):
        load_dataset(tmp_path)


def test_corpus_meeting_key는_production_tsid를_거부한다(tmp_path: Path) -> None:
    lines = valid_export().splitlines()
    first = json.loads(lines[0])
    first["corpusMeetingKey"] = "0K9GVJT2C4Q2B"
    lines[0] = json.dumps(first, separators=(",", ":")).encode()
    export = b"\n".join(lines) + b"\n"
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    with pytest.raises(PrivateEvalError, match="corpusMeetingKey"):
        load_dataset(tmp_path)


def test_한_meeting은_split과_type이_하나여야_한다(tmp_path: Path) -> None:
    lines = valid_export().splitlines()
    second = json.loads(lines[1])
    second["split"] = "TEST"
    lines[1] = json.dumps(second, separators=(",", ":")).encode()
    export = b"\n".join(lines) + b"\n"
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    with pytest.raises(PrivateEvalError, match="meeting-disjoint split"):
        load_dataset(tmp_path)


def test_duplicate_json_key는_last_wins로_수용하지_않는다(tmp_path: Path) -> None:
    lines = valid_export().splitlines()
    first = lines[0].replace(
        b'"text":"',
        b'"text":"reviewed","text":"',
        1,
    )
    lines[0] = first
    export = b"\n".join(lines) + b"\n"
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    with pytest.raises(PrivateEvalError, match="duplicate JSON key"):
        load_dataset(tmp_path)


def test_export_sha검증은_전체_bytearray를_만들지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export = valid_export()
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    def reject_buffer() -> None:
        raise AssertionError("export 전체를 bytearray로 누적하면 안 됩니다")

    monkeypatch.setattr(private_records, "bytearray", reject_buffer, raising=False)

    assert len(load_dataset(tmp_path).records) == 11240


def test_export_text안의_production_tsid를_거부한다(tmp_path: Path) -> None:
    lines = valid_export().splitlines()
    first = json.loads(lines[0])
    first["text"] = "기존 note 0K9GVJT2C4Q2B를 확인해 주세요"
    lines[0] = json.dumps(first, ensure_ascii=False, separators=(",", ":")).encode()
    export = b"\n".join(lines) + b"\n"
    contract = manifest(export_sha=sha(export))
    write_private_files(tmp_path, export, contract)

    with pytest.raises(PrivateEvalError, match="production TSID"):
        load_dataset(tmp_path)
