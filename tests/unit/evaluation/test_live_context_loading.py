from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from tests.evaluation.live_context.loading import (
    PrivateEvalError,
    load_private_eval_dataset,
)
from tests.evaluation.live_context.private_contract import (
    parse_manifest,
    validate_private_runtime,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    approval as _approval,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    json_sha as _json_sha,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    load_dataset as _load,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    manifest as _manifest,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    now as _now,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    sha as _sha,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    valid_export as _valid_export,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    write_json as _write_json,
)
from tests.unit.evaluation.live_context_private_fixtures import (
    write_private_files as _write_private_files,
)

ROOT_ENV = "APP452_PRIVATE_EVAL_ROOT"


def test_private_eval_root는_env에서만_읽는다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ROOT_ENV, raising=False)

    with pytest.raises(PrivateEvalError, match=ROOT_ENV):
        _load()


def test_public_loader가_private_runtime을_먼저_검증한다(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "present")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "present")
    monkeypatch.setenv("LANGFUSE_ENVIRONMENT", "production")
    with pytest.raises(PrivateEvalError, match="LANGFUSE_PUBLIC_KEY"):
        load_private_eval_dataset(root=tmp_path)


def test_private_runtime은_langfuse가_명시적으로_꺼져야_한다() -> None:
    valid = {
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
        "LANGFUSE_ENVIRONMENT": "private-eval",
    }

    validate_private_runtime(valid)

    for key, value in (
        ("LANGFUSE_PUBLIC_KEY", "present"),
        ("LANGFUSE_SECRET_KEY", "present"),
        ("LANGFUSE_ENVIRONMENT", "eval"),
        ("LANGCHAIN_TRACING_V2", "true"),
        ("LANGSMITH_TRACING", "1"),
    ):
        with pytest.raises(PrivateEvalError):
            validate_private_runtime(valid | {key: value})


def test_manifest와_approval_검증_전에는_export를_열지_않는다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    manifest = _manifest(export_sha=_sha(b"missing export"))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha="bad-manifest-sha", export_sha=manifest["export"]["sha256"]),
    )

    with pytest.raises(PrivateEvalError, match="manifestSha"):
        _load(root)


def test_manifest_필수_계약을_fail_closed로_검증한다(tmp_path: Path) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a","split":"TRAIN"}\n'
    manifest = _manifest(export_sha=_sha(export)) | {"unresolvedFindings": 1}
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)

    with pytest.raises(PrivateEvalError, match="unresolvedFindings"):
        _load(root)


def test_manifest는_고정된_여섯_meeting_type만_받는다() -> None:
    raw = _manifest(export_sha="0" * 64)
    raw["meetingTypes"] = [f"TYPE_{index}" for index in range(6)]

    with pytest.raises(PrivateEvalError, match="fixed six types"):
        parse_manifest(json.dumps(raw).encode())


def test_manifest도_duplicate_json_key를_거부한다() -> None:
    raw = json.dumps(_manifest(export_sha="0" * 64)).encode()
    duplicated = raw.replace(b'"purpose":', b'"purpose":"shadow","purpose":', 1)

    with pytest.raises(PrivateEvalError, match="duplicate JSON key"):
        parse_manifest(duplicated)


def test_approval은_세_역할과_만료를_검증한다(tmp_path: Path) -> None:
    root = tmp_path
    export = b'{"corpusMeetingKey":"meeting-a","split":"TRAIN"}\n'
    manifest = _manifest(export_sha=_sha(export))
    approval = _approval(
        manifest_sha=_json_sha(manifest),
        export_sha=manifest["export"]["sha256"],
        expires_at=(_now() - timedelta(days=1)).isoformat(),
    )
    _write_json(root / "manifest.json", manifest)
    _write_json(root / "approval.json", approval)
    (root / "export.jsonl").write_bytes(export)

    with pytest.raises(PrivateEvalError, match="expired"):
        _load(root)


def test_export_sha까지_맞아야_dataset을_반환하고_iterator가_records를_읽는다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    export = _valid_export()
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)

    dataset = _load(root)

    assert dataset.manifest.session_count == 88
    assert dataset.manifest.segment_count == 11240
    records = tuple(dataset.iter_export_records())
    assert len(records) == 11240
    assert records[0].corpus_meeting_key == "M0001"


def test_export_sha는_전체_read_bytes없이_streaming으로_검증한다(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path
    export = _valid_export()
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    original_read_bytes = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        if path.name == "export.jsonl":
            raise AssertionError("export.jsonl must be hashed by streaming")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)

    dataset = _load(root)

    assert len(tuple(dataset.iter_export_records())) == 11240


def test_export_load가_production_id를_거부한다(
    tmp_path: Path,
) -> None:
    root = tmp_path
    lines = _valid_export().splitlines()
    first = json.loads(lines[0])
    first["noteId"] = "0K9GVJT2C4Q2B"
    lines[0] = json.dumps(first, separators=(",", ":")).encode()
    export = b"\n".join(lines) + b"\n"
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    with pytest.raises(PrivateEvalError, match="production identifier"):
        _load(root)


def test_export_json_오류는_원문을_출력하지_않는다(tmp_path: Path) -> None:
    root = tmp_path
    lines = _valid_export().splitlines()
    lines[-1] = b"private transcript raw"
    export = b"\n".join(lines) + b"\n"
    manifest = _manifest(export_sha=_sha(export))
    _write_json(root / "manifest.json", manifest)
    _write_json(
        root / "approval.json",
        _approval(manifest_sha=_json_sha(manifest), export_sha=manifest["export"]["sha256"]),
    )
    (root / "export.jsonl").write_bytes(export)
    with pytest.raises(PrivateEvalError) as exc:
        _load(root)

    assert "not valid JSON" in str(exc.value)
    assert "private transcript raw" not in str(exc.value)


@pytest.mark.parametrize("filename", ["manifest.json", "approval.json", "export.jsonl"])
def test_private_dataset의_모든_input_symlink를_거부한다(tmp_path: Path, filename: str) -> None:
    export = _valid_export()
    manifest = _manifest(export_sha=_sha(export))
    _write_private_files(tmp_path, export, manifest)
    source = tmp_path / filename
    external = tmp_path.parent / f"{tmp_path.name}-outside-{filename}"
    external.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(external)

    with pytest.raises(PrivateEvalError, match="symlink"):
        _load(tmp_path)
