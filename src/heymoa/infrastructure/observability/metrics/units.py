from typing import Any

__all__ = ["count", "ms"]


def count(value: Any) -> int:
    """값을 정수로 셉니다. 정수로 바꿀 수 없으면 0입니다."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def ms(seconds: float) -> int:
    return round(seconds * 1000)
