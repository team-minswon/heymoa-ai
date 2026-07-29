"""계약이 정한 에러 코드입니다.

**web 밖에 둡니다.** use case가 실패를 이 코드로 분류하는데, `platform/web` 아래 두면
안쪽 레이어가 웹 계층을 알게 됩니다 (PR #72 리뷰 2회차 P2). 프레임워크를 안 씁니다.
"""

__all__ = [
    "CONTEXT_UNAVAILABLE",
    "INTERNAL",
    "INVALID_REQUEST",
    "LLM_PROVIDER_ERROR",
    "NOT_FOUND",
    "TIMEOUT",
]

INVALID_REQUEST = "INVALID_REQUEST"
NOT_FOUND = "NOT_FOUND"
LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
TIMEOUT = "TIMEOUT"
CONTEXT_UNAVAILABLE = "CONTEXT_UNAVAILABLE"
"""heymoa-server의 내부 조회 API에서 컨텍스트를 못 받았습니다. LLM 장애와 구분합니다."""

INTERNAL = "INTERNAL"
"""LLM도 컨텍스트도 아닌 우리 쪽 실패입니다 (checkpoint DB 등).

LLM 장애와 뭉뚱그리면 server 로그에 "AI가 죽었다"로 남아서 코드를 나눈 의미가 없어집니다.
"""
