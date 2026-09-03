__all__ = [
    "AnalysisFailedError",
    "AnalysisTimeoutError",
    "ApprovalNotFoundError",
    "ContextUnavailableError",
    "DomainError",
    "DrainingError",
    "SearchUnavailableError",
]


class DomainError(Exception):
    """서비스가 스스로 판단해서 낸 실패입니다."""


class AnalysisFailedError(DomainError):
    """분석을 끝내지 못했습니다."""


class AnalysisTimeoutError(AnalysisFailedError):
    """제한 시간 안에 분석이 안 끝났습니다."""


class ContextUnavailableError(DomainError):
    """대화에 필요한 노트 맥락을 가져오지 못했습니다."""


class SearchUnavailableError(DomainError):
    """전사를 찾지 못했습니다. 색인이나 임베딩이 답하지 않습니다."""


class ApprovalNotFoundError(DomainError):
    """기다리는 승인이 없습니다. 시간이 지났거나 대화가 이미 끊겼습니다."""


class DrainingError(DomainError):
    """종료 중이라 새 턴을 받지 않습니다. 도는 턴을 마치는 중입니다."""
