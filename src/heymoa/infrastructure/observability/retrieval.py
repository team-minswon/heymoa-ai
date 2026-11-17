import logging
from collections.abc import Sequence

from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel

__all__ = ["record_channels"]

logger = logging.getLogger(__name__)


def record_channels(found: Sequence[RetrievedHitDto]) -> None:
    """인출 채널별 개수만 로그로 남깁니다. 질의와 결과 본문은 싣지 않습니다."""
    if not found:
        return
    counts = dict.fromkeys(RetrievalChannel, 0)
    for retrieved in found:
        for channel in retrieved.channels:
            counts[channel] += 1
    logger.info(
        "인출 채널: hits=%d %s",
        len(found),
        " ".join(f"{channel.value.lower()}={n}" for channel, n in counts.items()),
    )
