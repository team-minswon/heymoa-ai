__all__ = ["ContextUnavailableError"]


class ContextUnavailableError(Exception):
    """컨텍스트를 못 가져왔습니다. server가 "AI가 죽었나"와 "내가 안 줬나"를 갈라 봅니다."""
