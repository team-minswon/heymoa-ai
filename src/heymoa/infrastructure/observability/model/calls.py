"""모델 호출마다 호출 수·토큰·실비를 프롬프트 이름과 모델별로 세고 span 하나를 남깁니다."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Meter
from opentelemetry.trace import Span, Status, StatusCode, Tracer

from heymoa.infrastructure.llm.gateway.usage import normalize

__all__ = ["ModelCall", "ModelCallLabels", "ModelCallObserver"]


@dataclass(frozen=True, slots=True)
class ModelCallLabels:
    prompt: str
    prompt_version: str
    model: str

    def as_attributes(self) -> dict[str, str]:
        """지표 라벨을 만듭니다. 버전은 넣지 않습니다."""
        return {"prompt": self.prompt, "model": self.model}

    def as_span_attributes(self) -> dict[str, str]:
        return {**self.as_attributes(), "prompt_version": self.prompt_version}


class ModelCallObserver:
    def __init__(self, meter: Meter | None = None, tracer: Tracer | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.model.call")
        self._tokens = selected.create_counter("heymoa.model.tokens")
        self._cost = selected.create_counter("heymoa.model.cost", unit="USD")
        self._tracer = tracer or trace.get_tracer(__name__)

    def start_call(self, labels: ModelCallLabels) -> "ModelCall":
        """모델 호출 하나를 엽니다. 떠 있는 span 이 있으면 그 아래에 엽니다."""
        span = self._tracer.start_span(
            "model_call",
            attributes={f"heymoa.{k}": v for k, v in labels.as_span_attributes().items()},
        )
        return ModelCall(labels, span, self._calls, self._tokens, self._cost)


@dataclass(slots=True)
class ModelCall:
    """열린 모델 호출 하나입니다. 끝·실패·취소·포기 중 하나로 닫고, 두 번 닫아도 한 번만 셉니다."""

    labels: ModelCallLabels
    span: Span
    _calls: Counter
    _tokens: Counter
    _cost: Counter
    _closed: bool = False

    def finish(self, usage: Mapping[str, Any] | None, cost: float | None) -> None:
        """끝난 호출을 셉니다. 실비를 받지 못했으면 비용은 남기지 않습니다."""
        if not self._close():
            return
        base = self.labels.as_attributes()
        counted = normalize(usage)
        tokens = {
            "input": counted.input_tokens,
            "cache_read": counted.cache_read_tokens,
            "cache_write": counted.cache_write_tokens,
            "output": counted.output_tokens,
            "reasoning": counted.reasoning_tokens,
        }
        for kind, count in tokens.items():
            if count:
                self._tokens.add(count, {**base, "kind": kind})
        if cost is not None:
            self._cost.add(cost, base)
        self._calls.add(1, {**base, "outcome": "ok", "error_type": "none"})
        self.span.set_attributes({f"heymoa.tokens.{k}": v for k, v in tokens.items()})
        self.span.end()

    def fail(self, error_type: str) -> None:
        if not self._close():
            return
        self._calls.add(
            1, {**self.labels.as_attributes(), "outcome": "error", "error_type": error_type}
        )
        self.span.set_status(Status(StatusCode.ERROR, error_type))
        self.span.end()

    def cancel(self) -> None:
        """취소된 호출을 성공·실패와 따로 셉니다."""
        if not self._close():
            return
        self._calls.add(
            1, {**self.labels.as_attributes(), "outcome": "cancelled", "error_type": "none"}
        )
        self.span.set_attribute("heymoa.outcome", "cancelled")
        self.span.end()

    def abandon(self) -> None:
        """끝 소식을 받지 못한 호출을 버립니다. 세지 않고 span 만 닫습니다."""
        if self._close():
            self.span.set_attribute("heymoa.outcome", "unknown")
            self.span.end()

    def _close(self) -> bool:
        if self._closed:
            return False
        self._closed = True
        return True
