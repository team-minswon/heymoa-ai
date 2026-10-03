import asyncio
from collections.abc import Sequence

from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.persistence.search.unavailable import surviving

__all__ = ["FusedTranscriptReader"]


class FusedTranscriptReader(TranscriptReader):
    """순위만 합칩니다. 점수를 정규화하면 그 변환이 또 하나의 튜닝 대상이 됩니다."""

    def __init__(self, lanes: Sequence[TranscriptReader], k: int) -> None:
        if not lanes:
            raise ValueError("레인이 하나도 없습니다")
        self._lanes = tuple(lanes)
        self._k = k

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        if not scope:
            return []
        # 각 레인이 예산만큼만 보면 합친 뒤 상위가 얇아집니다. 레인 수만큼 넓게 봅니다.
        depth = limit * len(self._lanes)
        # **한 레인이 죽어도 나머지로 답합니다.** 축을 늘린 것이 실패 확률을 늘리는 쪽으로
        # 작동하면 안 됩니다. 전부 죽었을 때만 검색 실패로 올립니다.
        settled = await asyncio.gather(
            *(lane.find_similar(scope, query, depth) for lane in self._lanes),
            return_exceptions=True,
        )
        found = surviving(settled)
        if not found:
            raise SearchUnavailableError("모든 레인이 실패했습니다")
        scores: dict[tuple[str, int, str], float] = {}
        channels: dict[tuple[str, int, str], set[RetrievalChannel]] = {}
        for lane_hits in found:
            for rank, retrieved in enumerate(lane_hits, start=1):
                key = _key(retrieved.hit)
                scores[key] = scores.get(key, 0.0) + 1.0 / (self._k + rank)
                channels.setdefault(key, set()).update(retrieved.channels)
        # 점수가 같으면 노트·시각 순입니다. 같은 입력이 같은 순서를 내야 합니다.
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        return [
            RetrievedHitDto(
                SearchHitVo(note_id=k[0], start_ms=k[1], text=k[2]), frozenset(channels[k])
            )
            for k in ranked[:limit]
        ]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """어느 레인으로든 찾을 수 있는 회의입니다. 검색처럼 한 레인이 죽어도 나머지로 답합니다."""
        settled = await asyncio.gather(
            *(lane.find_indexed_notes(note_ids) for lane in self._lanes), return_exceptions=True
        )
        found = surviving(settled)
        if not found:
            raise SearchUnavailableError("모든 레인이 실패했습니다")
        return frozenset().union(*found)


def _key(hit: SearchHitVo) -> tuple[str, int, str]:
    return (hit.note_id, hit.start_ms, hit.text)
