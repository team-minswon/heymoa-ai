"""ai 가 Valkey 에 붙는 클라이언트 — 실제 Valkey.

몰림 시험(동시 100턴)에서 턴이 흐르다 `MaxConnectionsError` 로 죽었습니다. redis-py 의 기본 풀은
연결 100개가 다 나가 있으면 기다리지 않고 바로 던집니다. 조각 쓰기 · 중지 감시 · 잠금 늘리기가 한꺼번에
몰리는 순간이 그 자리입니다. 여기서 보는 것은 「다 차면 빌 때까지 기다렸다 쓴다」입니다.
"""

import asyncio

import pytest

from heymoa.infrastructure.config.settings import StreamSettings
from heymoa.infrastructure.persistence.valkey.client import create_valkey


async def test_연결이_다_나가_있으면_빌_때까지_기다렸다_쓴다(
    valkey_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VALKEY_URL", valkey_url)
    client = create_valkey(StreamSettings(), max_connections=2)
    try:
        # 연결 하나를 0.2초씩 쥐는 명령 여섯. 둘씩 세 차례 돌아야 다 끝납니다.
        results = await asyncio.gather(
            *(client.blpop([f"없는-키-{i}"], timeout=0.2) for i in range(6)),
            return_exceptions=True,
        )
    finally:
        await client.aclose()

    assert results == [None] * 6
