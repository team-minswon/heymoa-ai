from typing import Any

__all__ = ["count", "ms"]


def count(value: Any) -> int:
    """모르는 값은 0으로 셉니다. 계측이 응답을 받은 뒤에 붙어서, 여기서 터지면 그 응답을 버립니다."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def ms(seconds: float) -> int:
    return round(seconds * 1000)
