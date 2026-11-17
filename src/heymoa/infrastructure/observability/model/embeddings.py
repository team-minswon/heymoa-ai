"""임베딩 호출의 호출 수·토큰·소요 시간을 잽니다. 토큰은 과금 단위와 같은 인코더로 직접 셉니다."""

import logging
import time
from collections.abc import Callable, Coroutine, Sequence
from typing import Any, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.measuring import Measurement, Outcome, measure

__all__ = ["EmbeddingSource", "EmbeddingUse", "MeasuredEmbeddings", "UseRecorder"]


class EmbeddingSource(Protocol):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


class UseRecorder(Protocol):
    def record(
        self, *, kind: str, model: str, texts: int, tokens: int, elapsed_ms: int, outcome: str
    ) -> None: ...


logger = logging.getLogger(__name__)

_USE_OUTCOMES: dict[Outcome, str] = {"success": "ok", "failure": "error", "cancelled": "cancelled"}
"""지표 `heymoa.embedding.*` 의 결과 라벨 값입니다."""


class EmbeddingUse:
    """호출 수와 토큰은 지표로, 텍스트 수와 소요는 로그로 남깁니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.embedding.call")
        self._tokens = selected.create_counter("heymoa.embedding.token")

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
            self._tokens.add(tokens, attributes)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "임베딩 지표를 남기지 못했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )


class MeasuredEmbeddings:
    """임베딩 구현을 감싸 호출을 잽니다. 실패는 그대로 다시 던집니다."""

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
        def record(seen: Measurement[T]) -> None:
            self._use.record(
                kind=kind,
                model=self.model,
                texts=len(texts),
                tokens=self._count(texts),
                elapsed_ms=round(seen.elapsed_ms),
                outcome=_USE_OUTCOMES[seen.outcome],
            )

        return await measure(call, record, monotonic=self._monotonic)

    def _count(self, texts: Sequence[str]) -> int:
        """토큰 수를 셉니다. 세다 실패하면 호출을 막지 않습니다."""
        try:
            return sum(self._size_of(text) for text in texts)
        except Exception:  # noqa: BLE001
            return 0
