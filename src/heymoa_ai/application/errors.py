"""계약이 정하는 에러 코드. presentation과 application이 같은 문자열을 쓰게 합니다.

계약: `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`
"""

__all__ = ["CONTEXT_UNAVAILABLE", "INVALID_REQUEST", "LLM_PROVIDER_ERROR", "TIMEOUT"]

INVALID_REQUEST = "INVALID_REQUEST"
LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
TIMEOUT = "TIMEOUT"
CONTEXT_UNAVAILABLE = "CONTEXT_UNAVAILABLE"
"""heymoa-server의 내부 조회 API에서 컨텍스트를 못 받았습니다. LLM 장애와 구분합니다."""
