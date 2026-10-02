from enum import StrEnum

__all__ = ["BatchGate"]


class BatchGate(StrEnum):
    """무엇이 batch를 터뜨렸는지입니다. 실측에서 TIME이 지배합니다."""

    TOKEN = "TOKEN"  # noqa: S105
    TIME = "TIME"
    QUIET = "QUIET"
    BOUNDARY = "BOUNDARY"
    BACKLOG_PAGE = "BACKLOG_PAGE"
