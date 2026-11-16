"""외부 의존성을 열다 하나가 실패하면 앞서 연 것만 닫히는가."""

from typing import Any

import httpx
import pytest

from heymoa.infrastructure import injection
from heymoa.infrastructure.container import connections as module
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.policies.loading import load_policies

POLICIES = load_policies()


class _Engine:
    disposed = False

    def dispose(self) -> None:
        self.disposed = True


class _Stream:
    closed = False

    async def aclose(self) -> None:
        self.closed = True


class _Opened:
    """연 것을 대역으로 바꿔 끼우고 들고 있습니다."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.engine = _Engine()
        self.stream = _Stream()
        self.embedding_http: httpx.AsyncClient | None = None
        monkeypatch.setattr(module, "create_engine", lambda *_, **__: self.engine)
        monkeypatch.setattr(module, "TransactionRunner", lambda *_: object())
        monkeypatch.setattr(injection, "_COMPONENTS", [])
        monkeypatch.setattr(module, "build_embeddings_source", self._embeddings)
        monkeypatch.setattr(module, "build_judge_client", lambda *_: None)
        monkeypatch.setattr(module, "create_valkey", lambda _: self.stream)

    def _embeddings(self, *_: Any, http: httpx.AsyncClient, **__: Any) -> object:
        self.embedding_http = http
        return object()


def _fail(*_: Any) -> Any:
    raise RuntimeError("열기 실패")


async def _open() -> None:
    async with module.open_connections(Settings.from_env(), POLICIES):
        pass


async def test_Valkey를_못_열면_앞서_만든_DB_엔진을_닫습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _Opened(monkeypatch)
    monkeypatch.setattr(module, "create_valkey", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.engine.disposed


async def test_Valkey를_못_열면_앞서_연_임베딩_요청_풀을_닫습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _Opened(monkeypatch)
    monkeypatch.setattr(module, "create_valkey", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.embedding_http is not None and opened.embedding_http.is_closed


async def test_server_클라이언트를_못_만들면_앞서_연_Valkey를_닫습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _Opened(monkeypatch)
    monkeypatch.setattr(module, "build_server_client", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.stream.closed
