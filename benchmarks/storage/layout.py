"""결과 버킷의 키 배치입니다. 실행은 lane 별로 쌓고, 카세트와 데이터셋은 lane 사이에서 나눠 씁니다.

```
<lanes>/<lane>/runs/<실행>/...                 결과 폴더 전체
<lanes>/<lane>/index/<UTC 시각>-<실행>.json     manifest 요약 한 장. 이름순이 시간순입니다
<cassettes>/<카세트 파일>                        요청 내용 주소
<datasets>/<데이터셋>/<지문>/...                 store 스냅숏
```

이름은 전부 바깥(정의 파일·버킷 목록)에서 오므로 한 마디씩 검사합니다. 받을 때 키가 로컬
폴더 밖을 가리키면 그 자리에 파일이 써집니다.
"""

from datetime import UTC, datetime
from pathlib import PurePosixPath

from benchmarks.settings import StorageSettings
from benchmarks.storage.errors import InvalidKeyError

__all__ = ["StorageLayout", "object_key", "relative_path"]

_INDEX_TIME = "%Y%m%dT%H%M%SZ"
_UNSAFE_SEGMENTS = frozenset({"", ".", ".."})
_UNSAFE_CHARACTERS = ("/", "\\", "\x00")


class StorageLayout:
    def __init__(self, settings: StorageSettings) -> None:
        self._settings = settings

    def run_prefix(self, lane: str, run: str) -> str:
        return f"{self._settings.lanes}/{_segment(lane)}/runs/{_segment(run)}/"

    def index_key(self, lane: str, run: str, at: datetime) -> str:
        """시각은 UTC 로 맞춥니다. 기계마다 시각대가 달라도 이름순이 시간순이어야 합니다."""
        if at.tzinfo is None:
            raise InvalidKeyError("색인 시각에 시각대가 없습니다. UTC 로 맞출 수 없습니다.")
        stamp = at.astimezone(UTC).strftime(_INDEX_TIME)
        return f"{self._settings.lanes}/{_segment(lane)}/index/{stamp}-{_segment(run)}.json"

    def cassette_key(self, name: str) -> str:
        return f"{self._settings.cassettes}/{_segment(name)}"

    def dataset_prefix(self, dataset: str, fingerprint: str) -> str:
        return f"{self._settings.datasets}/{_segment(dataset)}/{_segment(fingerprint)}/"


def object_key(prefix: str, relative: str) -> str:
    """접두사 아래 `/` 로 나뉜 상대 경로의 키입니다."""
    return prefix + "/".join(_segment(part) for part in relative.split("/"))


def relative_path(prefix: str, key: str) -> PurePosixPath:
    """버킷 키를 접두사 기준 상대 경로로 되돌립니다. 접두사 밖을 가리키면 거절합니다."""
    if not key.startswith(prefix):
        raise InvalidKeyError(f"키가 접두사 `{prefix}` 아래에 있지 않습니다: {key!r}")
    return PurePosixPath(object_key("", key.removeprefix(prefix)))


def _segment(name: str) -> str:
    if name in _UNSAFE_SEGMENTS or any(c in name for c in _UNSAFE_CHARACTERS):
        raise InvalidKeyError(f"버킷 키에 쓸 수 없는 이름입니다: {name!r}")
    return name
