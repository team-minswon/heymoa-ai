from typing import Protocol

__all__ = ["DIMENSIONS", "Embeddings"]

DIMENSIONS = 1536
"""마이그레이션이 만드는 컬럼과 같아야 합니다."""


class Embeddings(Protocol):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...
