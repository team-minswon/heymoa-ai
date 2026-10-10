"""회차를 건너 같은 판정을 다시 부르지 않게 하는 캐시입니다. 레포 밖 `EXPERIMENT_HOME/cache/` 에 둡니다.

키는 입력 전체(프롬프트 지문 포함)의 해시라, 프롬프트나 근거가 바뀌면 자연히 다시 부릅니다.
"""

import hashlib
import json
from typing import Any

from benchmarks.meeting_links.data import EXPERIMENT_HOME

__all__ = ["JsonCache", "fingerprint"]


def fingerprint(*parts: Any) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:24]


class JsonCache:
    def __init__(self, name: str) -> None:
        self._path = EXPERIMENT_HOME / "cache" / f"{name}.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._items: dict[str, Any] = {}
        if self._path.exists():
            for line in self._path.read_text("utf-8").splitlines():
                row = json.loads(line)
                self._items[row["k"]] = row["v"]

    def get(self, key: str) -> Any:
        return self._items.get(key)

    def put(self, key: str, value: Any) -> None:
        self._items[key] = value
        with self._path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"k": key, "v": value}, ensure_ascii=False) + "\n")
