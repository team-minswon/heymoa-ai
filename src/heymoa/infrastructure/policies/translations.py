"""코드가 한국어 원문을 갖는 문구(`code/*`)의 번역을 고릅니다."""

from collections.abc import Mapping

__all__ = ["translated"]


def translated(phrases: Mapping[str, str], prefix: str) -> Mapping[str, str] | None:
    """`prefix` 아래 번역이 있으면 문구 묶음을, 없으면 None 입니다. None 이면 코드의 한국어 원문을 씁니다.

    언어를 묻지 않습니다. 한국어 문구 묶음에는 `code/*` 번역이 없어서, 조립이 그 언어의 묶음을 넘기기만 하면 됩니다.
    """
    return phrases if any(key.startswith(prefix) for key in phrases) else None
