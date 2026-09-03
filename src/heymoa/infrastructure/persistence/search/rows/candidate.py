from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS, EmbeddingStatus

__all__ = ["CandidateIndexRecord"]


class CandidateIndexRecord(Base):
    """후보를 표면형·의미 축으로 재기 위한 최소한입니다.

    **후보의 정본이 아닙니다.** revision·status·근거는 스냅샷이 매 주기 실어 오고 그쪽이
    항상 더 최신입니다. 사본을 두면 둘이 밀린 것을 대조하는 코드가 따라 붙습니다.

    여기 남는 것은 검색이 재는 본문과 그 벡터, 그리고 배치 행이 후보를 되짚는 키입니다.
    `created_sequence` 만 스냅샷과 겹치는데, 그것을 읽는 자리가 스냅샷이 없는 DB 안이라
    (`units.py` 의 배치 삽입) 뺄 수가 없습니다.
    """

    __tablename__ = "candidate_index"

    candidate_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    note_id: Mapped[str] = mapped_column(String(13))
    created_sequence: Mapped[int] = mapped_column(BigInteger)
    """이 후보를 낳은 구간입니다. 배치 행이 뒤늦게 들어올 때 후보를 되짚는 키입니다."""
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_status: Mapped[str] = mapped_column(Text, default=EmbeddingStatus.PENDING)

    # 되돌린 옛 앱이 읽는 칸입니다. 새 앱은 안 읽지만 실제 값을 씁니다 — 기본값만 남기면
    # 롤백한 앱이 revision 1 로 읽어 그 후보를 계속 뺍니다. 다음 배포의 후속 마이그레이션이
    # 칸을 지울 때 같이 지웁니다.
    revision: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(8))
    close_reason: Mapped[str | None] = mapped_column(String(16))
    attributes: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    """옛 앱이 포기 표식(`embedding_abandoned`)을 읽던 자리입니다. 상태 컬럼과 같이 움직입니다."""
