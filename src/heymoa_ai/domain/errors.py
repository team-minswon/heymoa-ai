__all__ = [
    "AnalysisFailedError",
    "AnalysisTimeoutError",
    "ChatFailedError",
    "ContextUnavailableError",
]


class AnalysisFailedError(Exception):
    """분석이 끝내 실패했습니다. 원인 예외는 `__cause__`에 있습니다.

    provider 예외를 여기로 감싸는 이유는 use case가 openai나 httpx를 import할 수 없기 때문입니다.
    """


class AnalysisTimeoutError(AnalysisFailedError):
    """provider 타임아웃이거나 노드 제한 시간을 넘겼습니다.

    server가 재시도할 가치가 있다고 판단하는 신호라서 다른 실패와 구분합니다.
    """


class ChatFailedError(Exception):
    """채팅 턴이 끝내 실패했습니다. 원인 예외는 `__cause__`에 있습니다.

    분석과 같은 이유로 여기 있습니다 — use case가 openai나 httpx를 import할 수 없습니다.
    """


class ContextUnavailableError(ChatFailedError):
    """heymoa-server의 내부 조회 API에서 컨텍스트를 못 가져왔습니다.

    LLM 장애와 구분하는 이유는 계약이 코드를 나눠 뒀기 때문입니다 — server가
    "AI가 죽었나"와 "내가 안 줬나"를 로그에서 갈라 봅니다.
    """
