__all__ = ["AnalysisFailedError", "AnalysisTimeoutError"]


class AnalysisFailedError(Exception):
    """분석이 끝내 실패했습니다. 원인 예외는 `__cause__`에 있습니다.

    provider 예외를 여기로 감싸는 이유는 use case가 openai나 httpx를 import할 수 없기 때문입니다.
    """


class AnalysisTimeoutError(AnalysisFailedError):
    """provider 타임아웃이거나 노드 제한 시간을 넘겼습니다.

    server가 재시도할 가치가 있다고 판단하는 신호라서 다른 실패와 구분합니다.
    """
