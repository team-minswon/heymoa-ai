"""프롬프트 버전 식별자를 만듭니다."""

import hashlib

__all__ = ["prompt_version"]


def prompt_version(text: str) -> str:
    """본문을 UTF-8 로 인코딩한 sha256 으로 버전을 만듭니다."""
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
