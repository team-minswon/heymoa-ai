"""끝난 실행의 결과 폴더를 결과 버킷에 보관하고, 보관한 것을 로컬 자리로 받습니다.

**올리기는 실패해도 예외를 올리지 않습니다.** 결과는 로컬에 그대로 남고, 무엇을 어느 버전으로 올렸고
무엇이 실패했는지를 결과 폴더의 `storage.json` 한 장에 적습니다. 같은 폴더를 다시 올리면 전부 다시
올립니다 — 버킷은 같은 키에 버전을 쌓을 뿐입니다. `Receipt`·`DatasetSnapshotStatus` 은 올리기의 반환값이라 같은
파일에 둡니다.
"""

import json
import shutil
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from benchmarks.cassette.store import FileCassette
from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import BodyCheck, dataset_fingerprint, load_index_rows
from benchmarks.experiment.manifest import ExperimentRecord, now
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.settings import BenchmarkEnv
from benchmarks.storage.errors import StorageError, UploadError
from benchmarks.storage.layout import StorageLayout
from benchmarks.storage.s3 import S3ResultStore, StoredObject
from benchmarks.storage.session import AccessCheck, AwsClients, check_access

__all__ = ["NO_BUCKET", "ClientFactory", "Receipt", "ResultArchive", "DatasetSnapshotStatus"]

ClientFactory = Callable[[BenchmarkEnv], AwsClients]
"""`.env` 값으로 AWS 클라이언트를 엽니다. 실제로는 `open_clients` 이고 테스트는 메모리 대역을 넘깁니다."""

NO_BUCKET = "BENCHMARK_RESULTS_BUCKET 이 비어 원격 보관을 안 했습니다"

_META = "meta"
"""데이터셋 스냅숏 안에서 카드·색인 사본이 사는 자리입니다. store 본문은 이 이름을 쓰지 않습니다."""

_INDEX_FIELDS = (
    "run",
    "sequence",
    "kind",
    "workflow",
    "variable",
    "dataset",
    "dataset_fingerprint",
    "mode",
    "code_rev",
    "code_dirty",
    "cassette_hash",
    "expected",
    "actual",
    "failed",
    "stopped_by",
    "judge_mode",
    "started_at",
    "finished_at",
    "ok",
)
"""lane 색인 한 장에 옮기는 manifest 필드입니다. 버킷 목록만 보고 어느 실행을 받을지 고르는 데 필요한 만큼입니다."""


class DatasetSnapshotStatus(StrEnum):
    """데이터셋 store 스냅숏을 어떻게 했나입니다."""

    UPLOADED = "uploaded"
    ALREADY_STORED = "already_stored"
    FAILED = "failed"
    NO_STORE = "no_store"
    """로컬에 store 본문이 없습니다. 샘플만 쓰는 데이터셋은 커밋돼 있어 올릴 것이 없습니다."""

    NO_FINGERPRINT = "no_fingerprint"
    """manifest 에 데이터셋 지문이 없습니다. 지문 없이는 스냅숏 자리를 정할 수 없습니다."""

    NOT_ATTEMPTED = "not_attempted"


@dataclass(frozen=True, slots=True)
class Receipt:
    """결과 보관 한 번의 영수증입니다. `storage.json` 에 그대로 적습니다. 자격 증명은 담지 않습니다."""

    remote: bool
    reason: str = ""
    """원격 보관을 안 한 이유입니다."""

    bucket: str = ""
    lane: str = ""
    run: str = ""
    objects: tuple[StoredObject, ...] = ()
    failed: tuple[str, ...] = ()
    """올리지 못한 키입니다. 같은 폴더를 다시 올리면 이 키도 다시 올립니다."""

    missing_cassettes: tuple[str, ...] = ()
    """실행이 쓴 카세트인데 로컬에 파일이 없어 못 올린 키입니다."""

    dataset: DatasetSnapshotStatus = DatasetSnapshotStatus.NOT_ATTEMPTED
    error: str = ""
    """올리기를 멈춘 오류입니다. 세션 만료면 로그인 명령이 들어 있습니다."""

    uploaded_at: str = ""

    @property
    def is_stored(self) -> bool:
        """원격 보관을 했고 빠진 것이 없나입니다.

        로컬에 없어 못 올린 카세트도 빠진 것으로 셉니다. 실행이 쓴 녹음이 버킷에 없으면 받은 쪽에서
        그 결과를 재생하지 못합니다.
        """
        return self.remote and not self.failed and not self.missing_cassettes and not self.error


class ResultArchive:
    def __init__(self, env: BenchmarkEnv, layout: StorageLayout, connect: ClientFactory) -> None:
        self._env = env
        self._layout = layout
        self._connect = connect
        self._clients: AwsClients | None = None

    @property
    def is_remote_enabled(self) -> bool:
        return self._env.is_remote_enabled

    def check_access(self) -> AccessCheck:
        """SSO 세션과 버킷 접근을 확인합니다. 버킷에 쓰지 않습니다.

        Raises:
            StorageError: 세션이 없거나 만료됐고, 버킷에 접근하지 못했습니다.
        """
        return check_access(self._open(), self._bucket)

    def upload(self, folder: Path, *, cassettes: Path, datasets: Path) -> Receipt:
        """결과 폴더와 그 실행이 쓴 카세트·데이터셋 스냅숏을 올리고 lane 색인을 한 장 씁니다.

        버킷 설정이 없으면 AWS 에 붙지 않고 "원격 보관 안 함" 영수증만 남깁니다.

        Args:
            cassettes: 실행이 녹음을 읽고 쓴 카세트 폴더입니다.
            datasets: 실행이 읽은 데이터셋 뿌리입니다. 스냅숏은 그 아래 `store/<데이터셋>/` 입니다.

        Raises:
            OSError, ValueError, TypeError: 결과 폴더의 manifest 를 읽지 못했습니다.
        """
        record = ExperimentRecord.read(folder)
        target = ExperimentFolder(folder).storage
        if self.is_remote_enabled:
            # 앞 영수증이 결과 폴더와 함께 올라가 이번 올리기를 설명하는 것처럼 남지 않게 먼저 지웁니다.
            target.unlink(missing_ok=True)
            receipt = self._upload_record(folder, record, cassettes, datasets)
        else:
            receipt = Receipt(remote=False, reason=NO_BUCKET, uploaded_at=now())
        target.write_text(
            json.dumps(asdict(receipt), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return receipt

    def fetch_run(self, lane: str, run: str, results: Path) -> Path:
        """보관한 실행 폴더를 `<results>/<실행>/` 으로 받습니다.

        Raises:
            InvalidKeyError: 이름이 키 한 마디가 될 수 없습니다.
            FileExistsError: 받을 자리에 이미 있습니다.
            StorageError: 받을 것이 없거나 받다가 실패했습니다. 반쯤 받은 폴더는 남기지 않습니다.
        """
        self._layout.run_prefix(lane, run)  # 이름을 로컬 경로로 쓰기 전에 검사합니다
        return _fetch_into(results / run, lambda at: self._store().fetch_run(lane, run, at))

    def fetch_dataset(self, dataset: str, fingerprint: str, datasets: Path) -> Path:
        """지문으로 보관한 스냅숏을 `<datasets>/store/<데이터셋>/` 으로 받습니다. 실패는 `fetch_run` 과 같습니다."""
        self._layout.dataset_prefix(dataset, fingerprint)
        target = _fetch_into(
            datasets / "store" / dataset,
            lambda at: self._store().fetch_dataset(dataset, fingerprint, at),
        )
        _place_meta(target / _META, datasets, dataset)
        return target

    def upload_dataset(self, dataset: str, datasets: Path) -> tuple[str, tuple[StoredObject, ...]]:
        """실행 없이 데이터셋 하나를 지문 자리에 올립니다. 카드·색인(샘플 데이터셋이면 샘플도) 사본을 `meta/` 에 곁들입니다.

        store 는 버킷에 없는 키만 올립니다. 정답 버전(`gold/<버전>/`)을 더하면 그 키만 새로 올라갑니다.
        카드는 정답 버전을 적느라 지문이 같아도 바뀌므로 사본은 매번 다시 올립니다.

        Returns:
            지문과 올린 객체입니다. 받을 때 `fetch --dataset <이름> <지문>` 에 씁니다.

        Raises:
            CardNotFoundError, FileNotFoundError: 카드·색인, 또는 store 와 샘플이 둘 다 로컬에 없습니다.
            StorageError: 버킷에 올리지 못했습니다.
        """
        card = load_card(dataset, root=datasets)
        fingerprint = dataset_fingerprint(card, load_index_rows(card, root=datasets))
        source = datasets / "store" / dataset
        samples = datasets / "samples" / dataset
        if not source.is_dir() and not samples.is_dir():
            raise FileNotFoundError(f"올릴 store 도 샘플도 없습니다: {source}")
        store = self._store()
        snapshot = (
            (store.upload_dataset(dataset, fingerprint, source) or ()) if source.is_dir() else ()
        )
        meta = {f"{_META}/card.yaml": datasets / "cards" / f"{dataset}.yaml"} | {
            f"{_META}/index/{path.name}": path
            for path in sorted((datasets / "index" / dataset).glob("*.jsonl"))
        }
        if not source.is_dir():
            # 샘플 데이터셋(번역 셋)은 레포에 커밋되고, 결과 버킷에는 그 사본을 같은 지문 자리에 둡니다.
            meta |= {
                f"{_META}/samples/{path.relative_to(samples).as_posix()}": path
                for path in sorted(samples.rglob("*"))
                if path.is_file()
            }
        return fingerprint, (*snapshot, *store.overwrite_dataset_files(dataset, fingerprint, meta))

    def fetch_cassettes(self, folder: Path, cassettes: Path) -> tuple[str, ...]:
        """결과 폴더의 manifest 가 적은 카세트 중 로컬에 없는 것을 받습니다.

        Returns:
            받은 키입니다.
        """
        cassette = FileCassette(cassettes)
        keys = tuple(
            key
            for key in ExperimentRecord.read(folder).cassette_keys
            if not cassette.path_of(key).is_file()
        )
        if not keys:
            return ()
        cassettes.mkdir(parents=True, exist_ok=True)
        # 받다가 끊긴 파일이 카세트 자리에 남으면 다음 받기가 있는 것으로 보고 건너뜁니다.
        with tempfile.TemporaryDirectory(prefix=".fetching-", dir=cassettes) as staging:
            names = [cassette.path_of(key).name for key in keys]
            for path in self._store().fetch_cassettes(names, Path(staging)):
                path.replace(cassettes / path.name)
        return keys

    @property
    def _bucket(self) -> str:
        return self._env.results_bucket.strip()

    def _open(self) -> AwsClients:
        if self._clients is None:
            self._clients = self._connect(self._env)
        return self._clients

    def _store(self) -> S3ResultStore:
        return S3ResultStore(self._open(), self._bucket, self._layout)

    def _upload_record(
        self, folder: Path, record: ExperimentRecord, cassettes: Path, datasets: Path
    ) -> Receipt:
        """묶음(결과 폴더·카세트·스냅숏·색인)마다 따로 올립니다. 한 묶음이 일부 실패해도 다음 묶음을 올립니다."""
        # 부분 성공 목록과 마지막 경계 실패를 같은 지역 상태로 모아 언제나 영수증 하나를 돌려줍니다.
        lane, run = record.workflow, folder.name
        present, missing = _split_cassettes(record.cassette_keys, FileCassette(cassettes))
        stored: list[StoredObject] = []
        failed: list[str] = []
        dataset = DatasetSnapshotStatus.NOT_ATTEMPTED
        error = ""
        try:
            store = self._store()
            _collect(stored, failed, lambda: store.upload_run(lane, run, folder))
            if present:
                _collect(stored, failed, lambda: store.upload_cassettes(present))
            dataset = _upload_snapshot(
                store, record, datasets / "store" / record.dataset, stored, failed
            )
            summary = _index_summary(record, run, self._layout.run_prefix(lane, run))
            stored.append(store.write_index(lane, run, _started_at(record), summary))
        except StorageError as exc:
            error = str(exc)
        return Receipt(
            remote=True,
            bucket=self._bucket,
            lane=lane,
            run=run,
            objects=tuple(stored),
            failed=tuple(failed),
            missing_cassettes=missing,
            dataset=dataset,
            error=error,
            uploaded_at=now(),
        )


def _collect(
    stored: list[StoredObject], failed: list[str], upload: Callable[[], tuple[StoredObject, ...]]
) -> None:
    try:
        stored.extend(upload())
    except UploadError as exc:
        stored.extend(exc.stored)
        failed.extend(exc.failed)


def _upload_snapshot(
    store: S3ResultStore,
    record: ExperimentRecord,
    source: Path,
    stored: list[StoredObject],
    failed: list[str],
) -> DatasetSnapshotStatus:
    """store 스냅숏을 결과 버킷의 지문 자리에 올립니다.

    **카드의 `access`·`redistributable` 을 보지 않고 모든 데이터셋을 올립니다.** 결과 버킷은 SSO 역할만
    접근하는 비공개 자리라 재배포가 아니고, 재배포가 막힌 본문도 거기 있어야 실험을 다른 기계에서
    재현합니다. 공개 자리(레포·보고서 본문)에 싣는지는 `redistributable` 이 따로 막습니다.

    버킷에 있는 키를 건너뛰는 것은 띄우기 전 검사가 store 본문을 `body_sha` 로 대조한 실행뿐입니다. 그래야
    지문이 본문을 세어, 같은 지문 아래의 옛 본문이 이번 본문과 같습니다. 나머지는 전부 다시 올립니다.
    """
    if not record.dataset_fingerprint:
        return DatasetSnapshotStatus.NO_FINGERPRINT
    if not source.is_dir() or not any(path.is_file() for path in source.rglob("*")):
        return DatasetSnapshotStatus.NO_STORE
    upload = (
        store.upload_dataset
        if record.dataset_body_check == BodyCheck.STORE_BODY_SHA
        else store.overwrite_dataset
    )
    try:
        uploaded = upload(record.dataset, record.dataset_fingerprint, source)
    except UploadError as exc:
        stored.extend(exc.stored)
        failed.extend(exc.failed)
        return DatasetSnapshotStatus.FAILED
    if uploaded is None:
        return DatasetSnapshotStatus.ALREADY_STORED
    stored.extend(uploaded)
    return DatasetSnapshotStatus.UPLOADED


def _split_cassettes(
    keys: Iterable[str], cassette: FileCassette
) -> tuple[list[Path], tuple[str, ...]]:
    """로컬에 파일이 있는 카세트와 없는 키로 가릅니다."""
    paths = {key: cassette.path_of(key) for key in keys}
    present = [path for path in paths.values() if path.is_file()]
    return present, tuple(key for key, path in paths.items() if not path.is_file())


def _index_summary(record: ExperimentRecord, run: str, prefix: str) -> dict[str, object]:
    saved = asdict(record) | {"ok": record.ok}
    return {name: saved[name] for name in _INDEX_FIELDS} | {"folder": run, "prefix": prefix}


def _started_at(record: ExperimentRecord) -> datetime:
    """색인 이름의 시각입니다. 다시 올려도 같은 색인 키가 되게 실행 시작 시각을 씁니다."""
    if not record.started_at:
        raise StorageError("manifest 에 started_at 이 없어 lane 색인 이름을 정할 수 없습니다.")
    return datetime.fromisoformat(record.started_at)


def _place_meta(meta: Path, datasets: Path, dataset: str) -> None:
    """함께 받은 카드·색인 사본을 제자리로 옮깁니다. 로컬에 이미 있으면 레포의 것을 그대로 둡니다."""
    if not meta.is_dir():
        return
    card = datasets / "cards" / f"{dataset}.yaml"
    index = datasets / "index" / dataset
    if (meta / "card.yaml").is_file() and not card.exists():
        card.parent.mkdir(parents=True, exist_ok=True)
        (meta / "card.yaml").replace(card)
    if (meta / "index").is_dir() and not index.exists():
        index.parent.mkdir(parents=True, exist_ok=True)
        (meta / "index").replace(index)
    samples = datasets / "samples" / dataset
    if (meta / "samples").is_dir() and not samples.exists():
        samples.parent.mkdir(parents=True, exist_ok=True)
        (meta / "samples").replace(samples)
    shutil.rmtree(meta)
    if not any(meta.parent.iterdir()):
        meta.parent.rmdir()  # 샘플 데이터셋은 store 자리에 남는 것이 없습니다


def _fetch_into(target: Path, fetch: Callable[[Path], object]) -> Path:
    """옆 임시 폴더에 받은 뒤 한 번에 옮깁니다. 받다가 실패하면 임시 폴더째 지워 반쯤 받은 결과가 안 남습니다."""
    if target.exists():
        raise FileExistsError(f"받을 자리에 이미 있습니다: {target}. 옮기거나 지운 뒤 받습니다")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f".{target.name}-", dir=target.parent, ignore_cleanup_errors=True
    ) as staging:
        fetch(Path(staging))
        Path(staging).rename(target)
    return target
