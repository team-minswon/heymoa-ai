"""모델 호출이 함께 쓰는 `prompt_cache_key` 규칙입니다."""

__all__ = ["MAX_CACHE_KEY", "cache_key"]


MAX_CACHE_KEY = 64
"""provider 가 받는 캐시 키 길이 상한입니다."""

_VERSION_CHARS = 8
"""캐시 키에 쓰는 프롬프트 지문의 자릿수입니다."""


def cache_key(call: str, model_version: str, prompt_version: str, scope: str) -> str:
    """캐시 적중을 호출 지점·모델·프롬프트·범위별로 따로 세는 키를 만듭니다.

    Args:
        scope: 적중을 묶어 셀 단위입니다. 회의 중 호출은 노트 id, 회의 뒤 호출은 실행 id 입니다.
    """
    digest = prompt_version.rsplit(":", 1)[-1][:_VERSION_CHARS]
    tier = model_version.rsplit("/", 1)[-1]
    key = f"{call}:{tier}:{digest}:{scope}"
    return key[:MAX_CACHE_KEY]
