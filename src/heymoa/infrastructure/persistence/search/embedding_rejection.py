"""제공자가 입력을 거절한 본문을 가려 다시 묻지 않도록 합니다."""

from collections.abc import Sequence

from heymoa.infrastructure.failures import is_rejection
from heymoa.infrastructure.llm.gateway.failures import FailureKind, translate
from heymoa.infrastructure.persistence.search.embeddings import Embeddings

__all__ = ["ABANDONED_MODEL", "embed_each_or_abandon", "is_abandonable", "is_retryable"]

_INPUT_REJECTED = frozenset({FailureKind.INVALID_PROMPT, FailureKind.MODERATION_BLOCKED})
_INPUT_REJECTION_STATUSES = frozenset({400, 413, 422})
"""입력이 잘못됐다는 응답입니다. 같은 본문을 다시 보내도 같은 답이 옵니다."""

ABANDONED_MODEL = "abandoned"
"""포기한 행의 `embedding_model` 값입니다. 벡터는 비어 있고, revision 이 바뀌면 upsert 가 지웁니다."""


async def embed_each_or_abandon(
    embeddings: Embeddings, texts: Sequence[str]
) -> list[list[float] | None]:
    """본문들을 임베딩합니다. 묶음이 거절되면 한 줄씩 다시 물어 거절된 줄만 None 으로 돌려줍니다.

    Raises:
        ValueError: 받은 벡터 수가 본문 수와 다를 때입니다.
        Exception: 입력 거절이 아닌 실패(일시 실패 · 인증 실패)는 그대로 올립니다.
    """
    try:
        vectors = await embeddings.aembed_documents(list(texts))
    except Exception as error:
        if not is_abandonable(error):
            raise
        return [await _embed_one_or_none(embeddings, text) for text in texts]
    if len(vectors) != len(texts):
        raise ValueError("본문 임베딩 수가 본문 수와 다릅니다")
    return [list(vector) for vector in vectors]


async def _embed_one_or_none(embeddings: Embeddings, text: str) -> list[float] | None:
    try:
        return list((await embeddings.aembed_documents([text]))[0])
    except Exception as error:
        if not is_abandonable(error):
            raise
        return None


def is_abandonable(error: BaseException) -> bool:
    """이 행을 포기해도 되는지 봅니다. 입력 자체가 거절당했을 때만 참이고, 크레딧 부족 · 바쁨 · 권한 실패는 아닙니다."""
    kind = translate(error).kind
    if kind in _INPUT_REJECTED:
        return True
    return kind is FailureKind.UNKNOWN and _status_of(error) in _INPUT_REJECTION_STATUSES


def is_retryable(error: BaseException) -> bool:
    """다음 주기에 다시 하면 결과가 달라질 수 있는지 봅니다. 상태 코드가 없거나 5xx · 408 · 429 면 참입니다."""
    status = _status_of(error)
    return status is None or not is_rejection(status)


def _status_of(error: BaseException) -> int | None:
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "response", None), "status_code", None)
    return status if isinstance(status, int) else None
