"""외부 의존성을 열다 하나가 실패하면 앞서 연 것만 닫히는가."""

from typing import Any

import anyio
import httpx
import pytest

from heymoa.infrastructure import injection
from heymoa.infrastructure.connections import (
    Connection,
    check_all,
    database,
    embeddings,
    judge,
    server,
    valkey,
)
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
        monkeypatch.setattr(database, "create_engine", lambda *_, **__: self.engine)
        monkeypatch.setattr(database, "TransactionRunner", lambda *_: object())
        monkeypatch.setattr(injection, "_COMPONENTS", [])
        monkeypatch.setattr(embeddings, "build_embeddings_source", self._embeddings)
        monkeypatch.setattr(judge, "build_judge_client", lambda *_: None)
        monkeypatch.setattr(valkey, "create_valkey", lambda _: self.stream)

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
    monkeypatch.setattr(valkey, "create_valkey", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.engine.disposed


async def test_Valkey를_못_열면_앞서_연_임베딩_요청_풀을_닫습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _Opened(monkeypatch)
    monkeypatch.setattr(valkey, "create_valkey", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.embedding_http is not None and opened.embedding_http.is_closed


async def test_server_클라이언트를_못_만들면_앞서_연_Valkey를_닫습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _Opened(monkeypatch)
    monkeypatch.setattr(server, "build_server_client", _fail)

    with pytest.raises(RuntimeError):
        await _open()

    assert opened.stream.closed


class _Slow(Connection):
    def __init__(self, started: list[str], name: str) -> None:
        self._started = started
        self._name = name

    async def open(self, stack: Any) -> None:
        return None

    async def check(self) -> None:
        self._started.append(self._name)
        await anyio.sleep(0.05)


async def test_기동_확인은_동시에_돕니다() -> None:
    """게이트웨이 목록 조회와 임베딩 호출을 차례로 기다리면 기동이 그 합만큼 늦습니다."""
    started: list[str] = []

    with anyio.fail_after(0.09):
        await check_all([_Slow(started, "gateway"), _Slow(started, "embeddings")])

    assert sorted(started) == ["embeddings", "gateway"]


async def test_기동_확인이_하나라도_실패하면_기동이_실패합니다() -> None:
    class _Broken(Connection):
        async def open(self, stack: Any) -> None:
            return None

        async def check(self) -> None:
            raise ValueError("게이트웨이와 설정이 어긋남")

    with pytest.raises(ValueError, match="어긋남"):
        await check_all([_Broken()])
