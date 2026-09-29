"""임베딩 호출을 재는 자리입니다.

**돈이 나가는데 안 보이던 유일한 호출입니다.** 모델 호출은 세 레인 모두 토큰까지 세는데
임베딩은 호출 수도 안 셌습니다. 실시간 lane 은 cycle 마다 질의 하나를 임베딩하고 후보를
따로 던지므로, 회의 하나가 길어질수록 이쪽이 조용히 늘어납니다.

토큰은 **우리가 셉니다.** 클라이언트가 provider usage 를 안 돌려줘서 응답에서 읽을 수가
없습니다. 과금 단위와 같은 인코더로 세므로 추정이 아니라 같은 수입니다.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine, Sequence
from typing import Any, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.failure_sites import failure_where

__all__ = ["EmbeddingSource", "EmbeddingUse", "MeasuredEmbeddings", "UseRecorder"]


class EmbeddingSource(Protocol):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


class UseRecorder(Protocol):
    def record(
        self, *, kind: str, model: str, texts: int, tokens: int, elapsed_ms: int, outcome: str
    ) -> None: ...


logger = logging.getLogger(__name__)


class EmbeddingUse:
    """호출 수·텍스트 수·토큰·소요를 남깁니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.embedding.call")
        self._texts = selected.create_counter("heymoa.embedding.text")
        self._tokens = selected.create_counter("heymoa.embedding.token")
        self._duration = selected.create_histogram("heymoa.embedding.duration", unit="ms")

    def record(
        self, *, kind: str, model: str, texts: int, tokens: int, elapsed_ms: int, outcome: str
    ) -> None:
        try:
            logger.info(
                "임베딩 호출: kind=%s model=%s texts=%d tokens=%d elapsed_ms=%d outcome=%s",
                kind,
                model,
                texts,
                tokens,
                elapsed_ms,
                outcome,
            )
            attributes = {"kind": kind, "model": model, "outcome": outcome}
            self._calls.add(1, attributes)
            self._texts.add(texts, attributes)
            self._tokens.add(tokens, attributes)
            self._duration.record(elapsed_ms, attributes)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "임베딩 지표를 남기지 못했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )


class MeasuredEmbeddings:
    """임베딩 구현을 감싸 재기만 합니다. 실패도 그대로 올립니다.

    **모양이 원본과 같아야 합니다.** `EmbeddingSource`(실시간)와 `Embeddings`(색인·검색)가
    같은 두 메서드라, 이것 하나로 네 호출 자리를 전부 덮습니다.
    """

    def __init__(
        self,
        inner: EmbeddingSource,
        *,
        model: str,
        size_of: Callable[[str], int],
        use: UseRecorder | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self.model = model
        self._size_of = size_of
        self._use = use or EmbeddingUse()
        self._monotonic = monotonic

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._measured("documents", texts, self._inner.aembed_documents(texts))

    async def aembed_query(self, text: str) -> list[float]:
        return await self._measured("query", [text], self._inner.aembed_query(text))

    async def _measured[T](
        self, kind: str, texts: Sequence[str], call: Coroutine[Any, Any, T]
    ) -> T:
        started = self._monotonic()
        # **성공했을 때만 `ok` 로 올립니다.** 실패를 잡아서 내리는 쪽으로 쓰면 `CancelledError`
        # 처럼 `Exception` 이 아닌 것이 빠져나가 취소된 호출이 성공으로 집계됩니다.
        outcome = "error"
        try:
            result = await call
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        else:
            outcome = "ok"
            return result
        finally:
            self._use.record(
                kind=kind,
                model=self.model,
                texts=len(texts),
                tokens=self._count(texts),
                elapsed_ms=round((self._monotonic() - started) * 1000),
                outcome=outcome,
            )

    def _count(self, texts: Sequence[str]) -> int:
        """세다 실패해도 호출을 죽이지 않습니다. 계측이 본 기능을 끊으면 안 됩니다."""
        try:
            return sum(self._size_of(text) for text in texts)
        except Exception:  # noqa: BLE001
            return 0
