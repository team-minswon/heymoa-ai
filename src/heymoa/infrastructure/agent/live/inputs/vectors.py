"""의미 축의 질의 벡터를 만듭니다."""

import time
from collections import deque
from collections.abc import Callable
from typing import Protocol

__all__ = ["QUERY_SAMPLES", "EmbeddingSource", "QueryVectors"]

QUERY_SAMPLES = 1024
"""남겨 두는 최근 소요 표본 수입니다."""


class EmbeddingSource(Protocol):
    async def aembed_query(self, text: str) -> list[float]: ...


class QueryVectors:
    """질의 하나를 임베딩하고 걸린 시간을 표본으로 남깁니다."""

    def __init__(
        self,
        source: EmbeddingSource,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._source = source
        self._monotonic = monotonic
        self.query_ms: deque[int] = deque(maxlen=QUERY_SAMPLES)
        """질의 임베딩의 소요 표본입니다."""

    async def embed_query(self, query: str) -> tuple[float, ...] | None:
        """질의 하나를 임베딩합니다.

        Returns:
            실패하면 None 입니다. 그때는 의미 축 없이 두 축으로 검색합니다.
        """
        started = self._monotonic()
        try:
            return tuple(await self._source.aembed_query(query))
        except Exception:  # noqa: BLE001
            return None
        finally:
            self.query_ms.append(round((self._monotonic() - started) * 1000))
