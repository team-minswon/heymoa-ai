"""결과 저장소를 메모리 S3 대역에 붙여 올리기와 받기를 봅니다. 실제 버킷은 지울 수 없어 쓰지 않습니다."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from benchmarks.settings import StorageSettings
from benchmarks.storage.errors import (
    InvalidKeyError,
    NothingStoredError,
    SessionExpiredError,
    UploadError,
)
from benchmarks.storage.layout import StorageLayout
from benchmarks.storage.s3 import S3ResultStore
from benchmarks.storage.session import AwsClients
from tests.unit.benchmarks.storage.memory import BUCKET, MemoryS3

LAYOUT = StorageLayout(StorageSettings(lanes="lanes", cassettes="cassettes", datasets="datasets"))


@pytest.fixture
def s3() -> MemoryS3:
    return MemoryS3()


@pytest.fixture
def store(s3: MemoryS3) -> S3ResultStore:
    return S3ResultStore(AwsClients(profile="heymoa-sso", sts=object(), s3=s3), BUCKET, LAYOUT)


def _folder(root: Path) -> Path:
    files = {"manifest.json": b"{}", "records.jsonl": b"row\n", "grades/a.json": b"[1]"}
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(body)
    return root


def _contents(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_올린_실행_폴더를_받으면_같은_파일이_나온다(store: S3ResultStore, tmp_path: Path) -> None:
    source = _folder(tmp_path / "source")
    store.upload_run("live", "e001", source)

    store.fetch_run("live", "e001", tmp_path / "fetched")

    assert _contents(tmp_path / "fetched") == _contents(source)


def test_올리면_파일마다_키와_버전을_돌려준다(store: S3ResultStore, tmp_path: Path) -> None:
    stored = store.upload_run("live", "e001", _folder(tmp_path))

    assert {(o.key, o.version_id is not None) for o in stored} == {
        ("lanes/live/runs/e001/grades/a.json", True),
        ("lanes/live/runs/e001/manifest.json", True),
        ("lanes/live/runs/e001/records.jsonl", True),
    }


def test_같은_지문의_데이터셋은_다시_올리지_않는다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    folder = _folder(tmp_path)
    store.upload_dataset("ami-meetings-171", "ab12", folder)
    before = s3.puts

    store.upload_dataset("ami-meetings-171", "ab12", folder)

    assert s3.puts == before


def test_데이터셋을_올리다_실패했으면_다시_올릴_때_빠진_파일을_올린다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    folder = _folder(tmp_path)
    s3.failing.add("datasets/ami-meetings-171/ab12/records.jsonl")
    with pytest.raises(UploadError):
        store.upload_dataset("ami-meetings-171", "ab12", folder)
    s3.failing.clear()

    store.upload_dataset("ami-meetings-171", "ab12", folder)

    assert "datasets/ami-meetings-171/ab12/records.jsonl" in s3.objects


def test_이미_있는_데이터셋은_올린_것이_없다고_알린다(store: S3ResultStore, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    store.upload_dataset("ami-meetings-171", "ab12", folder)

    assert store.upload_dataset("ami-meetings-171", "ab12", folder) is None


def test_올린_데이터셋을_지문으로_받는다(store: S3ResultStore, tmp_path: Path) -> None:
    source = _folder(tmp_path / "source")
    store.upload_dataset("ami-meetings-171", "ab12", source)

    store.fetch_dataset("ami-meetings-171", "ab12", tmp_path / "fetched")

    assert _contents(tmp_path / "fetched") == _contents(source)


def test_카세트를_올리고_받는다(store: S3ResultStore, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "ff00.json").write_bytes(b'{"status": 200}')
    store.upload_cassettes([source / "ff00.json"])

    store.fetch_cassettes(["ff00.json"], tmp_path / "fetched")

    assert _contents(tmp_path / "fetched") == _contents(source)


def test_색인_한_장을_lane_색인_키로_쓴다(store: S3ResultStore, s3: MemoryS3) -> None:
    at = datetime(2026, 9, 14, 1, 2, 3, tzinfo=UTC)
    store.write_index("live", "e001", at, {"experiment": "smoke"})

    assert json.loads(s3.objects["lanes/live/index/20260914T010203Z-e001.json"]) == {
        "experiment": "smoke"
    }


def test_빈_폴더는_올린_것으로_치지_않는다(store: S3ResultStore, tmp_path: Path) -> None:
    with pytest.raises(NothingStoredError):
        store.upload_run("live", "e001", tmp_path)


def test_한_파일이_실패해도_나머지는_올린다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    s3.failing.add("lanes/live/runs/e001/grades/a.json")

    with pytest.raises(UploadError):
        store.upload_run("live", "e001", _folder(tmp_path))

    assert "lanes/live/runs/e001/records.jsonl" in s3.objects


def test_실패한_키를_오류에_담는다(store: S3ResultStore, s3: MemoryS3, tmp_path: Path) -> None:
    s3.failing.add("lanes/live/runs/e001/grades/a.json")

    with pytest.raises(UploadError) as raised:
        store.upload_run("live", "e001", _folder(tmp_path))

    assert raised.value.failed == ("lanes/live/runs/e001/grades/a.json",)


def test_일부가_실패해도_올라간_객체를_오류에_담는다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    s3.failing.add("lanes/live/runs/e001/grades/a.json")

    with pytest.raises(UploadError) as raised:
        store.upload_run("live", "e001", _folder(tmp_path))

    assert {each.key for each in raised.value.stored} == {
        "lanes/live/runs/e001/manifest.json",
        "lanes/live/runs/e001/records.jsonl",
    }


def test_올리는_중_세션이_만료되면_세션_만료다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    s3.expired = True

    with pytest.raises(SessionExpiredError):
        store.upload_run("live", "e001", _folder(tmp_path))


def test_받을_것이_없으면_실패한다(store: S3ResultStore, tmp_path: Path) -> None:
    with pytest.raises(NothingStoredError):
        store.fetch_run("live", "e404", tmp_path)


def test_버킷에_있는_경로_조작_키는_받지_않는다(
    store: S3ResultStore, s3: MemoryS3, tmp_path: Path
) -> None:
    s3.objects["lanes/live/runs/e001/../../../escape.txt"] = b"x"

    with pytest.raises(InvalidKeyError):
        store.fetch_run("live", "e001", tmp_path / "fetched")
