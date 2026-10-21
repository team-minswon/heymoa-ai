"""프롬프트를 어디서 읽었는지 셉니다. yml 로 돈 호출이 0 이 아니면 DB 를 못 읽은 것입니다.

어느 프롬프트인지는 지표에 달지 않고 경고 로그에 남깁니다.
"""

import logging
from enum import StrEnum

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["PromptSourceKind", "PromptSourceObserver"]

logger = logging.getLogger(__name__)


class PromptSourceKind(StrEnum):
    DB = "db"
    PINNED = "pinned"
    YML = "yml"


class PromptSourceObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._resolved = selected.create_counter("heymoa.prompt.resolve")
        self._fallback_reasons: dict[str, str] = {}
        """이름마다 마지막으로 경고한 대체 사유입니다. 키는 프롬프트 이름뿐이라 커지지 않습니다."""

    def report_source(self, name: str, source: PromptSourceKind) -> None:
        self._resolved.add(1, {"source": source.value})
        if source is not PromptSourceKind.YML:
            self._fallback_reasons.pop(name, None)

    def report_yml_fallback(self, name: str, reason: str) -> None:
        """DB 대신 yml 로 돈 호출입니다. 경고는 사유가 바뀔 때만 남기고, 호출 수는 메트릭이 셉니다."""
        self._resolved.add(1, {"source": PromptSourceKind.YML.value})
        if self._fallback_reasons.get(name) == reason:
            return
        self._fallback_reasons[name] = reason
        logger.warning("프롬프트를 DB 대신 yml 로 읽었습니다: prompt=%s reason=%s", name, reason)
