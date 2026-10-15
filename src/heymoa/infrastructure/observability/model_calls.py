"""모델 호출 하나마다 호출 수와 토큰을 프롬프트 이름·버전으로 셉니다.

라벨은 카운터에만 답니다. 지연 히스토그램에 달면 버킷 수만큼 시계열이 곱해집니다. 호출의 시작과 끝을
받는 쪽은 `llm/call_recorder.py` 이고, 여기는 받은 값을 그리기만 합니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.infrastructure.llm.usage import normalize

__all__ = ["ModelCallLabels", "ModelCallObserver"]


@dataclass(frozen=True, slots=True)
class ModelCallLabels:
    prompt: str
    prompt_version: str
    model: str

    def as_attributes(self) -> dict[str, str]:
        return {"prompt": self.prompt, "prompt_version": self.prompt_version, "model": self.model}


class ModelCallObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.model.call")
        self._tokens = selected.create_counter("heymoa.model.tokens")
        self._cost = selected.create_counter("heymoa.model.cost", unit="USD")

    def report_call(
        self, labels: ModelCallLabels, usage: Mapping[str, Any] | None, cost: float | None
    ) -> None:
        """끝난 호출입니다. 사용량은 게이트웨이·LangChain 어느 모양이든 받습니다.

        실비를 못 받은 호출은 비용을 올리지 않습니다. 0 으로 세면 공짜로 읽힙니다.
        """
        base = labels.as_attributes()
        if cost is not None:
            self._cost.add(cost, base)
        self._calls.add(1, {**base, "outcome": "ok"})
        counted = normalize(usage)
        for kind, count in (
            ("input", counted.input_tokens),
            ("cache_read", counted.cache_read_tokens),
            ("cache_write", counted.cache_write_tokens),
            ("output", counted.output_tokens),
            ("reasoning", counted.reasoning_tokens),
        ):
            if count:
                self._tokens.add(count, {**base, "kind": kind})

    def report_failure(self, labels: ModelCallLabels) -> None:
        self._calls.add(1, {**labels.as_attributes(), "outcome": "error"})
