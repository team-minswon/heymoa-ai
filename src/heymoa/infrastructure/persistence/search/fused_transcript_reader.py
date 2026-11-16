from collections.abc import Sequence
from functools import partial

from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.rank_fusion import fused_score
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
        """레인마다 `limit × 레인 수` 만큼 보고 순위를 합칩니다. 점수가 같으면 노트 · 시각 순입니다.

        **한 레인이 죽어도 나머지로 답합니다.** 전부 죽었을 때만 검색 실패로 올립니다.
        """
        if not scope:
            return []
        depth = limit * len(self._lanes)
        found = await surviving(
            partial(lane.find_similar, scope, query, depth) for lane in self._lanes
        )
        if not found:
            raise SearchUnavailableError("모든 레인이 실패했습니다")
        ranks: list[dict[tuple[str, int, str], int]] = []
        channels: dict[tuple[str, int, str], set[RetrievalChannel]] = {}
        for lane_hits in found:
            rank: dict[tuple[str, int, str], int] = {}
            for place, retrieved in enumerate(lane_hits, start=1):
                key = _key(retrieved.hit)
                rank.setdefault(key, place)
                channels.setdefault(key, set()).update(retrieved.channels)
            ranks.append(rank)
        ranked = sorted(channels, key=lambda key: (-fused_score(ranks, key, k=self._k), key))
        return [
            RetrievedHitDto(
                SearchHitVo(note_id=k[0], start_ms=k[1], text=k[2]), frozenset(channels[k])
            )
            for k in ranked[:limit]
        ]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """어느 레인으로든 찾을 수 있는 회의입니다. 검색처럼 한 레인이 죽어도 나머지로 답합니다."""
        found = await surviving(partial(lane.find_indexed_notes, note_ids) for lane in self._lanes)
        if not found:
            raise SearchUnavailableError("모든 레인이 실패했습니다")
        return frozenset().union(*found)


def _key(hit: SearchHitVo) -> tuple[str, int, str]:
    return (hit.note_id, hit.start_ms, hit.text)
