from heymoa.domain.value_objects.proposals.change import DropReason

__all__ = [
    "AnalysisFailedError",
    "AnalysisTimeoutError",
    "ApprovalNotFoundError",
    "ContextUnavailableError",
    "DomainError",
    "DrainingError",
    "InvalidChangeError",
    "LlmIncompleteError",
    "LlmStalledError",
    "SearchLimitError",
    "SearchUnavailableError",
    "ServiceRestartingError",
    "TitleUnavailableError",
    "TurnTimedOutError",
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
    """색인이나 임베딩이 답하지 않아 전사를 찾지 못했습니다."""


class SearchLimitError(DomainError):
    """요청한 검색 결과 수가 정책 상한을 넘었습니다."""


class ApprovalNotFoundError(DomainError):
    """기다리는 승인이 없습니다. 시간이 지났거나 대화가 이미 끊겼습니다."""


class LlmStalledError(DomainError):
    """모델 스트림이 답을 흘리다가 멈췄습니다."""


class TurnTimedOutError(DomainError):
    """턴이 실행 상한을 넘겨 멈췄습니다."""


class LlmIncompleteError(DomainError):
    """모델 응답이 완료 신호 없이 끝났습니다."""


class DrainingError(DomainError):
    """종료 중이라 새 턴을 받지 않습니다."""


class ServiceRestartingError(DomainError):
    """종료 중에 드레인 상한을 넘겨 도는 턴을 멈췄습니다."""


class CapacityError(DomainError):
    """태스크의 동시 턴 자리가 다 찼습니다. 다시 시도할 시각을 `retry_after` 초로 싣습니다."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("동시 턴 자리가 다 찼습니다")
        self.retry_after = retry_after


class InvalidChangeError(DomainError):
    """모델이 낸 변경 하나가 규칙을 어겼습니다. `reason` 에 버린 사유를 싣습니다."""

    def __init__(self, reason: DropReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class TitleUnavailableError(DomainError):
    """채팅 제목을 짓지 못했습니다."""
