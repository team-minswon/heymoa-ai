"""모델 응답을 키로 저장하고 되읽습니다.

키는 **요청 그대로**입니다. 프롬프트도 출력 스키마도 도구 목록도 본문에 들어 있어서, 그중
하나만 바뀌어도 다른 키가 됩니다. 조건을 바꾼 실험이 앞 조건의 응답을 집어 쓰는 일이 구조로
막힙니다.
"""

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

__all__ = ["Cassette", "CassetteMissError", "FileCassette", "Mode", "Reply", "key_of"]


class Mode(StrEnum):
    RECORD = "record"
    """모델을 부르고 응답을 저장합니다. 과금됩니다."""

    REPLAY = "replay"
    """저장된 응답만 씁니다. 없으면 실패합니다."""

    LIVE = "live"
    """모델을 부르고 저장하지 않습니다. 같은 실험을 다시 돌려도 같은 답이 아닙니다."""


class CassetteMissError(LookupError):
    """재생할 응답이 없습니다. **조용히 모델을 부르지 않습니다** — 그러면 재생 실험이
    과금되고, 그 사실이 기록 어디에도 안 남습니다."""


@dataclass(frozen=True, slots=True)
class Reply:
    """저장해 둔 응답 하나입니다."""

    status: int
    headers: dict[str, str]
    body: bytes


class Cassette(ABC):
    @abstractmethod
    def find(self, key: str) -> Reply | None:
        """그 키의 응답입니다. 없으면 해당 없음입니다."""

    @abstractmethod
    def save(self, key: str, reply: Reply) -> None:
        """응답을 그 키로 남깁니다. 같은 키가 있으면 덮습니다."""

    @abstractmethod
    def fingerprint(self) -> str:
        """지금 담고 있는 것의 지문입니다. 실험 기록이 이 값으로 카세트를 가립니다."""


class FileCassette(Cassette):
    """폴더 하나에 응답 하나씩 둡니다.

    키가 파일 이름이라 무엇이 들었는지 세는 것이 `ls` 하나입니다. 파일을 지우면 그 호출만
    다시 녹음하게 되므로, 프롬프트 하나를 고쳤을 때 전부 다시 살 필요가 없습니다.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def find(self, key: str) -> Reply | None:
        path = self.path_of(key)
        if not path.is_file():
            return None
        saved = json.loads(path.read_text(encoding="utf-8"))
        return Reply(
            status=saved["status"],
            headers=saved["headers"],
            body=bytes.fromhex(saved["body"]),
        )

    def save(self, key: str, reply: Reply) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        # 본문을 hex 로 둡니다. SSE 는 텍스트지만 바이트가 그대로여야 SDK 가 같은 것을 봅니다.
        self.path_of(key).write_text(
            json.dumps(
                {"status": reply.status, "headers": reply.headers, "body": reply.body.hex()},
                sort_keys=True,
            ),
            encoding="utf-8",
        )

    def fingerprint(self) -> str:
        if not self._folder.is_dir():
            return hashlib.sha256(b"").hexdigest()
        digest = hashlib.sha256()
        for path in sorted(self._folder.glob("*.json")):
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
        return digest.hexdigest()

    def path_of(self, key: str) -> Path:
        """그 키의 응답 파일 자리입니다. 결과 보관이 실행이 쓴 카세트를 파일로 올리고 받을 때 씁니다."""
        return self._folder / f"{key}.json"


def key_of(method: str, url: str, body: bytes) -> str:
    """요청 하나를 가리키는 키입니다.

    호스트를 빼고 경로만 씁니다. 게이트웨이 주소를 바꿔도 같은 실험이 같은 카세트를 씁니다.
    """
    digest = hashlib.sha256()
    for part in (method.upper().encode(), url.encode(), body):
        digest.update(part)
        digest.update(b"\x00")
    return digest.hexdigest()
