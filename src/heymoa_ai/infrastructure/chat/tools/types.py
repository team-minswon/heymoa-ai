"""도구가 물어야 하는 것들.

`ChatContext`(요청 스코프)와 다릅니다 — 이쪽은 앱 수명 동안 사는 클라이언트·저장소입니다.
"""

from dataclasses import dataclass
from typing import Any

from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore

__all__ = ["ChatDeps"]


@dataclass(frozen=True, slots=True)
class ChatDeps:
    context_client: HttpContextClient
    embeddings: Any
    """`OpenAIEmbeddings`입니다. 질문을 벡터로 바꿉니다."""
    store: PgEmbeddingStore
