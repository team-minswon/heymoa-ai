"""계약이 정하는 에러 코드. presentation과 application이 같은 문자열을 쓰게 합니다.

계약: `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`
"""

__all__ = ["INVALID_REQUEST", "LLM_PROVIDER_ERROR", "TIMEOUT"]

INVALID_REQUEST = "INVALID_REQUEST"
LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
TIMEOUT = "TIMEOUT"
