"""실행 결과·카세트·데이터셋 스냅숏·lane 색인을 결과 버킷에 올리고 받습니다.

버킷은 버전 관리되고 객체를 지울 수 없습니다. 같은 키로 다시 올리면 새 버전이 쌓일 뿐이라,
올리기가 중간에 실패하면 같은 명령을 다시 돌리면 됩니다. 지문·manifest 는 여기서 계산하지
않고 부르는 쪽이 넘깁니다. `StoredObject` 는 저장소의 반환값이라 같은 파일에 둡니다.
"""

import json
import shutil
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from benchmarks.storage.errors import (
    NothingStoredError,
    SessionExpiredError,
    StorageError,
    UploadError,
)
from benchmarks.storage.layout import StorageLayout, object_key, relative_path
from benchmarks.storage.session import SESSION_ERRORS, AwsClients, error_code

__all__ = ["S3ResultStore", "StoredObject"]


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    version_id: str | None
    """버킷 버전 관리가 준 id 입니다. 같은 키의 옛 결과를 이 값으로 되찾습니다."""


class S3ResultStore:
    def __init__(self, clients: AwsClients, bucket: str, layout: StorageLayout) -> None:
        self._s3 = clients.s3
        self._profile = clients.profile
        self._bucket = bucket
        self._layout = layout

    def upload_run(self, lane: str, run: str, folder: Path) -> tuple[StoredObject, ...]:
        """결과 폴더 전체를 올립니다. 멈추거나 실패로 끝난 실행도 그대로 올립니다."""
        return self._upload_folder(self._layout.run_prefix(lane, run), folder)

    def upload_cassettes(self, files: Iterable[Path]) -> tuple[StoredObject, ...]:
        """그 실행이 쓴 카세트 파일들을 파일 이름을 키로 올립니다."""
        return self._upload_files({self._layout.cassette_key(path.name): path for path in files})

    def upload_dataset(
        self, dataset: str, fingerprint: str, folder: Path
    ) -> tuple[StoredObject, ...] | None:
        """store 스냅숏을 지문 아래에 올립니다. 버킷에 이미 있는 키는 다시 올리지 않습니다.

        지문이 같으면 내용이 같아 있는 키를 건너뜁니다. 앞 올리기가 중간에 실패했으면 빠진 키만 올립니다.

        Returns:
            올린 객체들. 파일이 전부 이미 버킷에 있으면 올리지 않고 None 입니다.
        """
        prefix = self._layout.dataset_prefix(dataset, fingerprint)
        files = self._folder_files(prefix, folder)
        stored = set(self._list_keys(prefix))
        missing = {key: path for key, path in files.items() if key not in stored}
        if files and not missing:
            return None
        return self._upload_files(missing)

    def overwrite_dataset(
        self, dataset: str, fingerprint: str, folder: Path
    ) -> tuple[StoredObject, ...]:
        """store 스냅숏의 파일 전부를 지문 아래에 다시 올립니다. 버킷에 있는 키는 새 버전이 쌓입니다.

        지문이 본문을 세지 않아 같은 지문 아래의 옛 본문을 이번 본문으로 믿을 수 없을 때 씁니다.
        """
        return self._upload_folder(self._layout.dataset_prefix(dataset, fingerprint), folder)

    def overwrite_dataset_files(
        self, dataset: str, fingerprint: str, files: Mapping[str, Path]
    ) -> tuple[StoredObject, ...]:
        """지문 아래 상대 경로마다 파일을 다시 올립니다. 스냅숏에 곁들이는 카드·색인 사본이 이것입니다."""
        prefix = self._layout.dataset_prefix(dataset, fingerprint)
        return self._upload_files({object_key(prefix, name): path for name, path in files.items()})

    def write_index(
        self, lane: str, run: str, at: datetime, summary: Mapping[str, object]
    ) -> StoredObject:
        """lane 색인에 manifest 요약 한 장을 씁니다."""
        key = self._layout.index_key(lane, run, at)
        body = json.dumps(summary, ensure_ascii=False, sort_keys=True).encode("utf-8")
        with self._translate_errors():
            response = self._s3.put_object(Bucket=self._bucket, Key=key, Body=body)
        return _to_stored_object(key, response)

    def fetch_run(self, lane: str, run: str, destination: Path) -> tuple[Path, ...]:
        return self._download_prefix(self._layout.run_prefix(lane, run), destination)

    def fetch_dataset(self, dataset: str, fingerprint: str, destination: Path) -> tuple[Path, ...]:
        return self._download_prefix(self._layout.dataset_prefix(dataset, fingerprint), destination)

    def fetch_cassettes(self, names: Iterable[str], destination: Path) -> tuple[Path, ...]:
        targets = {self._layout.cassette_key(name): destination / name for name in names}
        for key, target in targets.items():
            self._download(key, target)
        return tuple(targets.values())

    def _upload_folder(self, prefix: str, folder: Path) -> tuple[StoredObject, ...]:
        return self._upload_files(self._folder_files(prefix, folder))

    @staticmethod
    def _folder_files(prefix: str, folder: Path) -> dict[str, Path]:
        files = sorted(path for path in folder.rglob("*") if path.is_file())
        return {object_key(prefix, path.relative_to(folder).as_posix()): path for path in files}

    def _upload_files(self, files: Mapping[str, Path]) -> tuple[StoredObject, ...]:
        """파일마다 따로 올립니다. 한 파일이 실패해도 나머지를 올리고, 세션 만료면 바로 멈춥니다."""
        if not files:
            raise NothingStoredError("올릴 파일이 없습니다.")
        stored: list[StoredObject] = []
        failed: list[str] = []
        for key, path in files.items():
            try:
                with path.open("rb") as body:
                    response = self._s3.put_object(Bucket=self._bucket, Key=key, Body=body)
            except SESSION_ERRORS as exc:
                raise SessionExpiredError(self._profile) from exc
            except (ClientError, BotoCoreError, OSError):
                failed.append(key)
                continue
            stored.append(_to_stored_object(key, response))
        if failed:
            raise UploadError(tuple(failed), tuple(stored))
        return tuple(stored)

    def _download_prefix(self, prefix: str, destination: Path) -> tuple[Path, ...]:
        keys = self._list_keys(prefix)
        if not keys:
            raise NothingStoredError(f"`{prefix}` 아래에 받을 것이 없습니다.")
        # 키를 전부 검사한 뒤에 씁니다. 중간에 거절하면 폴더에 반쯤 받은 결과가 남습니다.
        targets = {key: destination.joinpath(*relative_path(prefix, key).parts) for key in keys}
        for key, target in targets.items():
            self._download(key, target)
        return tuple(targets.values())

    def _list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        page: dict[str, Any] = {"Bucket": self._bucket, "Prefix": prefix}
        while True:
            with self._translate_errors():
                response = self._s3.list_objects_v2(**page)
            keys += [str(item["Key"]) for item in response.get("Contents", [])]
            if not response.get("IsTruncated"):
                return keys
            page["ContinuationToken"] = response["NextContinuationToken"]

    def _download(self, key: str, target: Path) -> None:
        with self._translate_errors():
            body = self._s3.get_object(Bucket=self._bucket, Key=key)["Body"]
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as file:
                shutil.copyfileobj(body, file)

    @contextmanager
    def _translate_errors(self) -> Iterator[None]:
        """boto 오류를 우리 오류로 옮깁니다."""
        try:
            yield
        except SESSION_ERRORS as exc:
            raise SessionExpiredError(self._profile) from exc
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"결과 버킷 호출이 실패했습니다({error_code(exc)}).") from exc


def _to_stored_object(key: str, response: Mapping[str, Any]) -> StoredObject:
    version = response.get("VersionId")
    return StoredObject(key=key, version_id=None if version is None else str(version))
