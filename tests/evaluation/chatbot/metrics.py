"""런타임이 낸 지표 한 줄을 받아 읽습니다.

**여기서 시간을 다시 재지 않습니다.** 두 벌로 재면 정의가 갈리고, 그때 어느 쪽을
믿을지 정할 근거가 없습니다. `scripts/measure_chat_latency.py`가 쓰는 길과 같습니다.
"""

import logging

__all__ = ["METRIC_LOGGER", "MetricRows", "number", "parse"]

METRIC_LOGGER = "heymoa.infrastructure.observability.metrics"

NONE = "없음"
"""아직 안 나온 값입니다. 0으로 읽으면 "즉시"가 되어 분포가 거짓말을 합니다."""


def parse(message: str) -> dict[str, str] | None:
    """지표 줄이면 `이름=값` 사전으로, 아니면 해당 없음으로 돌려줍니다."""
    if "first_token_ms" not in message:
        return None
    return dict(part.split("=", 1) for part in message.split() if "=" in part)


def number(row: dict[str, str] | None, name: str) -> int | None:
    """값이 없거나 측정되지 않았으면 해당 없음입니다. 0으로 세지 않습니다."""
    if row is None:
        return None
    raw = row.get(name)
    if raw is None or raw == NONE:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


class MetricRows(logging.Handler):
    """턴 하나가 낸 지표 줄을 받아 둡니다. 마지막 줄이 그 턴의 것입니다."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.rows: list[dict[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        row = parse(record.getMessage())
        if row is not None:
            self.rows.append(row)

    def last(self) -> dict[str, str] | None:
        return self.rows[-1] if self.rows else None
