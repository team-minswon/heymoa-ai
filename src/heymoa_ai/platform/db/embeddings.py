"""전사 임베딩 저장소.

**재적재는 지우고 넣기입니다.** 재분석이 오면 같은 `note_id`로 다시 들어오는데,
`analysis_id`로 지우면 재분석마다 `analysis_id`가 달라서 행이 쌓입니다.
한 트랜잭션 안에서 DELETE 다음 INSERT라 중간 상태가 밖에서 안 보입니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import BigInteger, Integer, String, Text, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa_ai.platform.db.engine import Base, Vector

__all__ = ["DIMENSIONS", "PgEmbeddingStore", "SearchHit", "TranscriptEmbeddingRow"]


@dataclass(frozen=True, slots=True)
class SearchHit:
    note_id: str
    text: str
    start_ms: int
    """청크 첫 발화의 시각입니다. "언제 나온 얘기인가"를 답하는 값입니다."""


DIMENSIONS = 1536
"""`text-embedding-3-small`의 차원입니다. 마이그레이션 `0003`과 같아야 합니다."""


class TranscriptEmbeddingRow(Base):
    __tablename__ = "transcript_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    note_id: Mapped[str] = mapped_column(String(32), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(BigInteger)
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))


@dataclass(frozen=True, slots=True)
class TranscriptChunk:
    index: int
    text: str
    start_ms: int
    """청크 첫 세그먼트의 시각입니다. 검색 결과가 "언제 나온 얘기인가"를 답하는 값입니다."""


class PgEmbeddingStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def replace(
        self, note_id: str, chunks: tuple[TranscriptChunk, ...], vectors: list[list[float]]
    ) -> None:
        """이 노트의 임베딩을 통째로 갈아끼웁니다.

        빈 `chunks`로 부르면 지우기만 합니다 — 전사가 사라진 노트를 재분석한 경우입니다.
        """
        async with self._session_factory() as session:
            # **같은 노트에 두 분석이 동시에 오면 직렬화해야 합니다.**
            # `analysis_id`가 다르면 큐의 중복 방지를 통과해서 둘 다 돕니다. 잠금이 없으면
            # 둘 다 `DELETE 0행`을 보고 같은 `(note_id, 0)`을 넣어 한쪽이 UNIQUE로 롤백되는데,
            # 진 쪽이 최신 전사였으면 **DB에는 오래된 청크만 남습니다.**
            # 트랜잭션 잠금이라 commit·rollback에서 자동으로 풀립니다.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:note_id))"), {"note_id": note_id}
            )
            await session.execute(
                delete(TranscriptEmbeddingRow).where(TranscriptEmbeddingRow.note_id == note_id)
            )
            session.add_all(
                [
                    TranscriptEmbeddingRow(
                        note_id=note_id,
                        chunk_index=chunk.index,
                        text=chunk.text,
                        start_ms=chunk.start_ms,
                        embedding=vector,
                    )
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ]
            )
            await session.commit()

    async def search(
        self, note_ids: Sequence[str], vector: list[float], limit: int = 5
    ) -> list[SearchHit]:
        """**`note_ids` 안에서만 찾습니다.** 이게 워크스페이스 경계입니다.

        `transcript_embeddings`에 `workspace_id` 컬럼이 없어서(APP-78 결정) 호출자가
        그 워크스페이스의 노트 목록을 받아 넘깁니다. 빈 목록이면 왕복 하나를 아낍니다 —
        SQLAlchemy가 `IN (NULL) AND (1 != 1)`로 컴파일해서 터지지는 않고 0행이 나옵니다.

        코사인 거리로 정렬합니다. `0003`의 HNSW 인덱스가 `vector_cosine_ops`입니다 —
        다른 연산자를 쓰면 인덱스를 안 타고 순차 스캔으로 떨어집니다.
        """
        if not note_ids:
            return []
        distance = TranscriptEmbeddingRow.embedding.cosine_distance(vector)
        async with self._session_factory() as session:
            rows = await session.execute(
                select(
                    TranscriptEmbeddingRow.note_id,
                    TranscriptEmbeddingRow.text,
                    TranscriptEmbeddingRow.start_ms,
                )
                .where(TranscriptEmbeddingRow.note_id.in_(note_ids))
                .order_by(distance)
                .limit(limit)
            )
        return [SearchHit(note_id=r[0], text=r[1], start_ms=r[2]) for r in rows.all()]

    async def count(self, note_id: str) -> int:
        """테스트와 운영 점검용입니다. 검색은 APP-108이 붙입니다."""
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(TranscriptEmbeddingRow.id).where(TranscriptEmbeddingRow.note_id == note_id)
            )
        return len(list(rows))
