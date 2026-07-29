"""계약이 정하는 에러 코드. presentation과 application이 같은 문자열을 쓰게 합니다.

계약: `git -C ../docs show origin/main:develop/MVP1/contracts/openapi3-ai.yml`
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
