__all__ = ["AnalysisFailedError", "AnalysisTimeoutError"]


class AnalysisFailedError(Exception):
    """분석이 끝내 실패했습니다. 원인은 `__cause__`에 있습니다.

    provider 예외를 감싸는 이유는 use case가 openai·httpx를 import할 수 없어서입니다.
    """


class AnalysisTimeoutError(AnalysisFailedError):
    """provider 타임아웃이거나 노드 제한 시간을 넘겼습니다. server가 재시도할 신호입니다."""
