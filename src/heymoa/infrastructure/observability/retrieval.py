import logging
from collections.abc import Sequence

from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.retrieval import RetrievalChannel

__all__ = ["record_channels"]

logger = logging.getLogger(__name__)


def record_channels(found: Sequence[RetrievedHit]) -> None:
    """어느 레인이 결과를 올렸는지 한 줄로 남깁니다.

    레인을 늘렸을 때 나아졌는지를 전체 지표로만 보면 죽은 레인을 못 찾습니다. 실험이
    live shortlist 에서 축별 기여를 재고서야 세 축이 다 일한다는 것을 알았습니다.

    질의도 결과 본문도 안 싣습니다. 개수만 남깁니다.
    """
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
