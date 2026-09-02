from typing import Protocol

__all__ = ["DIMENSIONS", "EmbeddingStatus", "Embeddings"]

DIMENSIONS = 1536
"""마이그레이션이 만드는 컬럼과 같아야 합니다."""


class EmbeddingStatus:
    """`embedding_status` 가 갖는 값입니다. 이 세 값이 임베딩 유무의 정본입니다."""

    PENDING = "PENDING"
    EMBEDDED = "EMBEDDED"
    ABANDONED = "ABANDONED"
    """제공자가 입력을 거절해 다시 안 묻는 행입니다. 재시도 대상과 '남은 것' 셈에서
    빠지지만 **커버리지에서는 안 빠집니다** — 임베딩 없는 행은 벡터 검색에서 안 잡히므로
    포기했더라도 그 회의는 미완입니다.
    """


class Embeddings(Protocol):
    model: str
    """이 벡터를 만든 모델입니다. 행에 같이 남겨야 모델을 바꿀 때 갈아끼울 것만 고릅니다."""

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...
