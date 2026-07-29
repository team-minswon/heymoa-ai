__all__ = [
    "AnalysisFailedError",
    "AnalysisTimeoutError",
    "ContextUnavailableError",
    "DomainError",
]


class DomainError(Exception):
    """서비스가 스스로 판단해서 낸 실패입니다."""


class AnalysisFailedError(DomainError):
    """분석을 끝내지 못했습니다."""


class AnalysisTimeoutError(AnalysisFailedError):
    """제한 시간 안에 분석이 안 끝났습니다."""


class ContextUnavailableError(DomainError):
    """대화에 필요한 노트 맥락을 가져오지 못했습니다."""
