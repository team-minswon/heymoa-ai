"""의미 축의 질의 쪽을 만듭니다.

**cycle 이 기다리는 임베딩은 이것 하나뿐입니다.** 후보와 배치 임베딩은 후보 피드 worker 가
cycle 밖에서 채워 Postgres 에 남깁니다 — 재기동마다 다시 사지 않고, 세 축을 한 저장소에
묻게 됩니다.

후보 벡터를 내용 해시로 들고 있던 in-process 캐시는 여기서 사라졌습니다. 회의 하나 안에서는
빨랐지만 재기동마다 임베딩을 다시 사야 했고, 어휘 축을 수제 3-gram 으로 따로 유지해야
했습니다.
"""

import time
from collections import deque
from collections.abc import Callable
from typing import Protocol

__all__ = ["QUERY_SAMPLES", "EmbeddingSource", "QueryVectors"]

QUERY_SAMPLES = 1024
"""소요 표본을 최근 몇 개까지 두나입니다. 운영 프로세스는 오래 살아 상한이 없으면 끝없이 쌓입니다."""


class EmbeddingSource(Protocol):
    async def aembed_query(self, text: str) -> list[float]: ...


class QueryVectors:
    """질의 하나를 임베딩하고 소요를 표본으로 남깁니다."""

    def __init__(
        self,
        source: EmbeddingSource,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._source = source
        self._monotonic = monotonic
        self.query_ms: deque[int] = deque(maxlen=QUERY_SAMPLES)
        """**cycle 이 기다리는 유일한 임베딩**의 소요입니다."""

    async def embed_query(self, query: str) -> tuple[float, ...] | None:
        """실패하면 `None` 입니다 — 의미 축 없이 두 축으로 돕니다.

        검색 한 축이 빠지는 것과 cycle 전체가 죽는 것 중에는 앞이 낫습니다.
        """
        started = self._monotonic()
        try:
            return tuple(await self._source.aembed_query(query))
        except Exception:  # noqa: BLE001 — 축 하나가 빠지는 것이 cycle 실패보다 낫습니다
            return None
        finally:
            self.query_ms.append(round((self._monotonic() - started) * 1000))
