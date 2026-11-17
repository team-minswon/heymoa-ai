from typing import Protocol

__all__ = ["DIMENSIONS", "EmbeddingStatus", "Embeddings"]

DIMENSIONS = 1536
"""임베딩 벡터 차원입니다. 마이그레이션이 만드는 컬럼과 같아야 합니다."""


class EmbeddingStatus:
    """`embedding_status` 칸이 갖는 값입니다."""

    PENDING = "PENDING"
    EMBEDDED = "EMBEDDED"
    ABANDONED = "ABANDONED"
    """제공자가 입력을 거절해 다시 묻지 않는 행입니다. 커버리지에서는 미완으로 셉니다."""


class Embeddings(Protocol):
    model: str
    """이 벡터를 만든 모델입니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...
