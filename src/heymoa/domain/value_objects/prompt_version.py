"""프롬프트 버전 식별자입니다. 원본이 yml이든 DB든 실제로 쓴 본문으로 정해집니다."""

import hashlib

__all__ = ["prompt_version"]


def prompt_version(text: str) -> str:
    """UTF-8 본문의 sha256 입니다. 같은 본문이면 어느 DB 에서든 같은 버전입니다."""
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
