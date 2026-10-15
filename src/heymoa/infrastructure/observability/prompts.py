"""프롬프트를 어디서 읽었는지 셉니다. yml 로 돈 호출이 0 이 아니면 DB 를 못 읽은 것입니다."""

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

    def report_source(self, name: str, source: PromptSourceKind) -> None:
        self._resolved.add(1, {"prompt": name, "source": source.value})

    def report_yml_fallback(self, name: str, reason: str) -> None:
        """DB 대신 yml 로 돈 호출입니다. 경고라서 heymoa error logs 경보로 갑니다."""
        self.report_source(name, PromptSourceKind.YML)
        logger.warning("프롬프트를 DB 대신 yml 로 읽었습니다: prompt=%s reason=%s", name, reason)
