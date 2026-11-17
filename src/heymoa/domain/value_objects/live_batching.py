from enum import StrEnum

__all__ = ["BatchGate"]


class BatchGate(StrEnum):
    """무엇이 배치를 터뜨렸는지 나타냅니다."""

    TOKEN = "TOKEN"  # noqa: S105
    TIME = "TIME"
    QUIET = "QUIET"
    BOUNDARY = "BOUNDARY"
    BACKLOG_PAGE = "BACKLOG_PAGE"
