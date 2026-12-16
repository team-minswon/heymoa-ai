"""코드가 한국어 원문을 갖는 문구(`code/*`)의 번역을 고릅니다."""

from collections.abc import Mapping

__all__ = ["translated"]


def translated(phrases: Mapping[str, str], prefix: str) -> Mapping[str, str] | None:
    """`prefix` 아래 번역 문구 묶음을 고릅니다.

    Returns:
        번역이 없으면 None 입니다. 이때는 코드의 한국어 원문을 씁니다.
    """
    return phrases if any(key.startswith(prefix) for key in phrases) else None
