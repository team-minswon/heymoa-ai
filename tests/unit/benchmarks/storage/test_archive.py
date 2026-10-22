"""실행 끝의 결과 보관을 메모리 대역에 붙여 봅니다. 실제 버킷은 지울 수 없어 쓰지 않습니다."""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from benchmarks.cassette.store import FileCassette, Reply
from benchmarks.datasets.fingerprint import BodyCheck
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.settings import BenchmarkEnv, StorageSettings
from benchmarks.storage.archive import DatasetSnapshotStatus, ResultArchive
from benchmarks.storage.errors import InvalidKeyError
from benchmarks.storage.layout import StorageLayout
from benchmarks.storage.session import AwsClients
from tests.unit.benchmarks.storage.memory import BUCKET, PROFILE, MemoryS3, MemorySts

LAYOUT = StorageLayout(StorageSettings(lanes="lanes", cassettes="cassettes", datasets="datasets"))
RUN = "e001-probe-2026-09-14-live"
DATASET = "synthetic-meetings-2"
RUN_PREFIX = f"lanes/live/runs/{RUN}/"


@dataclass(frozen=True, slots=True)
class Places:
    folder: Path
    cassettes: Path
    datasets: Path


def _archive(s3: MemoryS3, sts: MemorySts | None = None, *, bucket: str = BUCKET) -> ResultArchive:
    env = BenchmarkEnv(_env_file=None, aws_profile=PROFILE, results_bucket=bucket)
    clients = AwsClients(profile=PROFILE, sts=sts or MemorySts(), s3=s3)
    return ResultArchive(env, LAYOUT, lambda _: clients)


@pytest.fixture
def s3() -> MemoryS3:
    return MemoryS3()


@pytest.fixture
def places(tmp_path: Path) -> Places:
    folder = tmp_path / "results" / RUN
    folder.mkdir(parents=True)
    ExperimentRecord(
        "probe",
        1,
        "probe",
        "live",
        "prompt",
        DATASET,
        "replay",
        1,
        dataset_fingerprint="fp1",
        dataset_body_check=BodyCheck.STORE_BODY_SHA.value,
        cassette_keys=["used"],
        started_at="2026-09-14T01:02:03+00:00",
    ).write(folder)
    ExperimentFolder(folder).records.write_text("{}\n", encoding="utf-8")
    FileCassette(ExperimentFolder(folder).judge_cassettes).save("judged", Reply(200, {}, b"{}"))
    cassettes = tmp_path / "cassettes"
    for key in ("used", "other"):
        FileCassette(cassettes).save(key, Reply(200, {}, b"{}"))
    store = tmp_path / "datasets" / "store" / DATASET
    store.mkdir(parents=True)
    (store / "sessions.parquet").write_bytes(b"parquet")
    return Places(folder, cassettes, tmp_path / "datasets")


def _upload(archive: ResultArchive, places: Places) -> None:
    archive.upload(places.folder, cassettes=places.cassettes, datasets=places.datasets)


def test_결과_폴더를_올린다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert f"{RUN_PREFIX}records.jsonl" in s3.objects


def test_판정자_녹음도_결과_폴더와_함께_올린다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert f"{RUN_PREFIX}judge-cassettes/judged.json" in s3.objects


def test_그_실행이_쓴_카세트를_올린다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert "cassettes/used.json" in s3.objects


def test_그_실행이_안_쓴_카세트는_올리지_않는다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert "cassettes/other.json" not in s3.objects


def test_로컬에_없는_카세트는_영수증에_남긴다(s3: MemoryS3, places: Places) -> None:
    (places.cassettes / "used.json").unlink()

    receipt = _archive(s3).upload(
        places.folder, cassettes=places.cassettes, datasets=places.datasets
    )

    assert receipt.missing_cassettes == ("used",)


def test_데이터셋_스냅숏을_지문_아래에_올린다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert f"datasets/{DATASET}/fp1/sessions.parquet" in s3.objects


def test_같은_지문의_스냅숏은_건너뛴다(s3: MemoryS3, places: Places) -> None:
    archive = _archive(s3)
    _upload(archive, places)

    receipt = archive.upload(places.folder, cassettes=places.cassettes, datasets=places.datasets)

    assert receipt.dataset is DatasetSnapshotStatus.ALREADY_STORED


def test_store_본문을_검증하지_않은_실행은_같은_지문이어도_스냅숏을_다시_올린다(
    s3: MemoryS3, places: Places
) -> None:
    """지문이 변환 전 원천만 세면 같은 지문 아래의 옛 본문이 이번 본문과 다를 수 있습니다."""
    archive = _archive(s3)
    _upload(archive, places)
    record = ExperimentRecord.read(places.folder)
    record.dataset_body_check = BodyCheck.UNVERIFIED.value
    record.write(places.folder)

    receipt = archive.upload(places.folder, cassettes=places.cassettes, datasets=places.datasets)

    assert receipt.dataset is DatasetSnapshotStatus.UPLOADED


def test_store_가_없으면_스냅숏이_없다고_남긴다(s3: MemoryS3, places: Places) -> None:
    receipt = _archive(s3).upload(
        places.folder, cassettes=places.cassettes, datasets=places.datasets / "없음"
    )

    assert receipt.dataset is DatasetSnapshotStatus.NO_STORE


def test_lane_색인을_한_장_쓴다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    assert json.loads(s3.objects[f"lanes/live/index/20260914T010203Z-{RUN}.json"])["folder"] == RUN


def test_올린_키와_버전을_storage_json_에_남긴다(s3: MemoryS3, places: Places) -> None:
    _upload(_archive(s3), places)

    saved = json.loads(ExperimentFolder(places.folder).storage.read_text(encoding="utf-8"))
    versions = {item["key"]: item["version_id"] for item in saved["objects"]}
    assert versions["cassettes/used.json"] is not None


def test_앞_영수증은_버킷에_올리지_않는다(s3: MemoryS3, places: Places) -> None:
    archive = _archive(s3)
    _upload(archive, places)

    _upload(archive, places)

    assert f"{RUN_PREFIX}storage.json" not in s3.objects


def test_업로드가_실패해도_로컬_결과는_남는다(s3: MemoryS3, places: Places) -> None:
    s3.failing.add(f"{RUN_PREFIX}records.jsonl")

    _upload(_archive(s3), places)

    assert ExperimentFolder(places.folder).records.is_file()


def test_실패한_키를_영수증에_남긴다(s3: MemoryS3, places: Places) -> None:
    s3.failing.add(f"{RUN_PREFIX}records.jsonl")

    receipt = _archive(s3).upload(
        places.folder, cassettes=places.cassettes, datasets=places.datasets
    )

    assert receipt.failed == (f"{RUN_PREFIX}records.jsonl",)


def test_한_파일이_실패해도_같은_묶음에서_올라간_객체를_영수증에_남긴다(
    s3: MemoryS3, places: Places
) -> None:
    s3.failing.add(f"{RUN_PREFIX}records.jsonl")

    receipt = _archive(s3).upload(
        places.folder, cassettes=places.cassettes, datasets=places.datasets
    )

    assert f"{RUN_PREFIX}manifest.json" in {each.key for each in receipt.objects}


def test_한_묶음이_실패해도_다음_묶음을_올린다(s3: MemoryS3, places: Places) -> None:
    s3.failing.add(f"{RUN_PREFIX}records.jsonl")

    _upload(_archive(s3), places)

    assert "cassettes/used.json" in s3.objects


def test_다시_올리면_남은_키도_올라간다(s3: MemoryS3, places: Places) -> None:
    archive = _archive(s3)
    s3.failing.add(f"{RUN_PREFIX}records.jsonl")
    _upload(archive, places)
    s3.failing.clear()

    receipt = archive.upload(places.folder, cassettes=places.cassettes, datasets=places.datasets)

    assert receipt.is_stored


def test_올리는_중_세션이_만료되면_로그인_안내를_영수증에_남긴다(
    s3: MemoryS3, places: Places
) -> None:
    s3.expired = True

    receipt = _archive(s3).upload(
        places.folder, cassettes=places.cassettes, datasets=places.datasets
    )

    assert f"aws sso login --profile {PROFILE}" in receipt.error


def test_버킷_설정이_없으면_클라이언트를_열지_않고_원격_보관_안_함을_남긴다(
    places: Places,
) -> None:
    def refuse(_: BenchmarkEnv) -> AwsClients:
        raise AssertionError("버킷 설정이 없는데 AWS 에 붙었습니다")

    archive = ResultArchive(BenchmarkEnv(_env_file=None, results_bucket=""), LAYOUT, refuse)
    _upload(archive, places)

    saved = json.loads(ExperimentFolder(places.folder).storage.read_text(encoding="utf-8"))
    assert saved["remote"] is False


def test_받은_실행은_결과_자리에_둔다(s3: MemoryS3, places: Places, tmp_path: Path) -> None:
    archive = _archive(s3)
    _upload(archive, places)

    fetched = archive.fetch_run("live", RUN, tmp_path / "elsewhere")

    assert (fetched / "records.jsonl").is_file()


def test_받을_자리에_이미_있으면_받지_않는다(s3: MemoryS3, places: Places) -> None:
    archive = _archive(s3)
    _upload(archive, places)

    with pytest.raises(FileExistsError):
        archive.fetch_run("live", RUN, places.folder.parent)


def test_경로를_벗어나는_실행_이름은_받지_않는다(s3: MemoryS3, tmp_path: Path) -> None:
    with pytest.raises(InvalidKeyError):
        _archive(s3).fetch_run("live", "..", tmp_path / "results")


def test_받다가_실패하면_반쯤_받은_폴더를_남기지_않는다(
    s3: MemoryS3, places: Places, tmp_path: Path
) -> None:
    archive = _archive(s3)
    _upload(archive, places)
    s3.failing_gets.add(f"{RUN_PREFIX}records.jsonl")
    results = tmp_path / "elsewhere"

    with pytest.raises(Exception):  # noqa: B017, PT011 — 무엇으로 실패하든 남기지 않아야 합니다
        archive.fetch_run("live", RUN, results)

    assert list(results.iterdir()) == []


def test_실행이_쓴_카세트를_카세트_자리에_받는다(
    s3: MemoryS3, places: Places, tmp_path: Path
) -> None:
    archive = _archive(s3)
    _upload(archive, places)
    cassettes = tmp_path / "fresh-cassettes"

    archive.fetch_cassettes(places.folder, cassettes)

    assert (cassettes / "used.json").is_file()


def test_데이터셋을_지문으로_받아_store_에_둔다(
    s3: MemoryS3, places: Places, tmp_path: Path
) -> None:
    archive = _archive(s3)
    _upload(archive, places)
    datasets = tmp_path / "fresh-datasets"

    archive.fetch_dataset(DATASET, "fp1", datasets)

    assert (datasets / "store" / DATASET / "sessions.parquet").is_file()


def _local_dataset(root: Path, name: str = "ami-meetings-171") -> Path:
    """레포의 카드·색인을 옮기고 store 에 정답 버전 하나를 둡니다."""
    repo = Path("datasets")
    (root / "cards").mkdir(parents=True)
    (root / "cards" / f"{name}.yaml").write_bytes((repo / "cards" / f"{name}.yaml").read_bytes())
    (root / "index" / name).mkdir(parents=True)
    for path in (repo / "index" / name).glob("*.jsonl"):
        (root / "index" / name / path.name).write_bytes(path.read_bytes())
    store = root / "store" / name
    (store / "gold" / "gold-v1").mkdir(parents=True)
    (store / "sessions.parquet").write_bytes(b"sessions")
    (store / "gold" / "gold-v1" / "units.parquet").write_bytes(b"units")
    return root


def test_데이터셋을_올리고_빈_자리에서_받으면_store_카드_색인이_제자리에_선다(
    s3: MemoryS3, tmp_path: Path
) -> None:
    archive = _archive(s3)
    fingerprint, _ = archive.upload_dataset("ami-meetings-171", _local_dataset(tmp_path / "a"))
    empty = tmp_path / "b"

    archive.fetch_dataset("ami-meetings-171", fingerprint, empty)

    assert sorted(p.relative_to(empty).as_posix() for p in empty.rglob("*") if p.is_file()) == [
        "cards/ami-meetings-171.yaml",
        "index/ami-meetings-171/meeting.jsonl",
        "store/ami-meetings-171/gold/gold-v1/units.parquet",
        "store/ami-meetings-171/sessions.parquet",
    ]


def test_받을_때_로컬_카드가_있으면_레포의_카드를_둔다(s3: MemoryS3, tmp_path: Path) -> None:
    archive = _archive(s3)
    fingerprint, _ = archive.upload_dataset("ami-meetings-171", _local_dataset(tmp_path / "a"))
    local = tmp_path / "b"
    (local / "cards").mkdir(parents=True)
    (local / "cards" / "ami-meetings-171.yaml").write_text("레포 카드", encoding="utf-8")

    archive.fetch_dataset("ami-meetings-171", fingerprint, local)

    assert (local / "cards" / "ami-meetings-171.yaml").read_text(encoding="utf-8") == "레포 카드"


def test_정답_버전을_더해_다시_올리면_새_키와_카드_사본만_올린다(
    s3: MemoryS3, tmp_path: Path
) -> None:
    archive = _archive(s3)
    root = _local_dataset(tmp_path / "a")
    archive.upload_dataset("ami-meetings-171", root)
    (root / "store" / "ami-meetings-171" / "gold" / "gold-v2").mkdir()
    (root / "store" / "ami-meetings-171" / "gold" / "gold-v2" / "units.parquet").write_bytes(b"v2")

    fingerprint, stored = archive.upload_dataset("ami-meetings-171", root)

    assert sorted(o.key.split(f"{fingerprint}/", 1)[1] for o in stored) == [
        "gold/gold-v2/units.parquet",
        "meta/card.yaml",
        "meta/index/meeting.jsonl",
    ]


def test_받을_때_로컬_색인이_있으면_레포의_색인을_둔다(s3: MemoryS3, tmp_path: Path) -> None:
    archive = _archive(s3)
    fingerprint, _ = archive.upload_dataset("ami-meetings-171", _local_dataset(tmp_path / "a"))
    local = tmp_path / "b"
    (local / "index" / "ami-meetings-171").mkdir(parents=True)
    (local / "index" / "ami-meetings-171" / "meeting.jsonl").write_text("레포 색인", "utf-8")

    archive.fetch_dataset("ami-meetings-171", fingerprint, local)

    assert (local / "index" / "ami-meetings-171" / "meeting.jsonl").read_text(
        "utf-8"
    ) == "레포 색인"


def test_샘플_데이터셋도_올리고_빈_자리에서_받으면_샘플이_제자리에_선다(
    s3: MemoryS3, tmp_path: Path
) -> None:
    root = tmp_path / "a"
    repo = Path("datasets")
    name = "hardcase-rambling-ko-6"
    (root / "cards").mkdir(parents=True)
    (root / "cards" / f"{name}.yaml").write_bytes((repo / "cards" / f"{name}.yaml").read_bytes())
    (root / "index" / name).mkdir(parents=True)
    for path in (repo / "index" / name).glob("*.jsonl"):
        (root / "index" / name / path.name).write_bytes(path.read_bytes())
    (root / "samples" / name / "expect").mkdir(parents=True)
    (root / "samples" / name / "case.json").write_text("{}", encoding="utf-8")
    (root / "samples" / name / "expect" / "case.json").write_text("{}", encoding="utf-8")
    archive = _archive(s3)
    fingerprint, _ = archive.upload_dataset(name, root)
    empty = tmp_path / "b"

    archive.fetch_dataset(name, fingerprint, empty)

    assert sorted(p.relative_to(empty).as_posix() for p in empty.rglob("*") if p.is_file()) == [
        f"cards/{name}.yaml",
        f"index/{name}/session.jsonl",
        f"samples/{name}/case.json",
        f"samples/{name}/expect/case.json",
    ]
