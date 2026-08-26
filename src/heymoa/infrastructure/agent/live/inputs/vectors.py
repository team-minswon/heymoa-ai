"""검색의 의미 축 재료를 만듭니다.

**Postgres 를 쓰지 않습니다.** 회의 하나의 후보가 100~200개라 색인이 필요 없습니다 —
in-process cosine 이 더 빠릅니다. `pg_trgm`·`pgvector` 색인은 회의 **간** 검색과 지식그래프
연결이 필요로 하는 것이고, 그건 별개 작업입니다.

## 후보 임베딩은 cycle 이 기다리지 않습니다

`build` 가 하는 일은 둘이었습니다 — 새 후보를 임베딩하고, 질의를 임베딩하는 것. 앞엣것은
**이번 cycle 의 답에 필요하지 않습니다.** 새 후보는 방금 만들어진 것이라 지금 발화와 이어질
일이 없고, 다음 cycle 부터 쓰입니다. 그런데 cycle 이 그것을 기다리고 있었습니다.

live 는 8초 deadline 입니다. 그래서 후보 임베딩은 뒤로 던지고 질의 임베딩만 기다립니다.
다음 cycle 이 아직 못 받았으면 그 후보는 의미 축 점수가 0 입니다 — 최근·키워드 두 축은
그대로 도므로 사라지지 않고 순위만 낮아집니다. 한 cycle 늦는 것이 매 cycle 기다리는 것보다
낫습니다.

후보 content 는 immutable revision 에 매여 있으므로 **내용 해시로 캐시**합니다. AMEND 로
content 가 바뀌면 해시가 바뀌어 새로 임베딩합니다 — 옛 벡터를 물지 않습니다.
"""

import asyncio
import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from typing import Protocol

from heymoa.application.dto.live_context import CandidateHead
from heymoa.infrastructure.agent.live.inputs.retrieve import Vectors

__all__ = ["EmbeddingSource", "VectorCache"]


class EmbeddingSource(Protocol):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def aembed_query(self, text: str) -> list[float]: ...


MAX_ENTRIES = 4096
"""담아 둘 후보 벡터 수입니다.

분류기는 프로세스 하나가 회의 전부를 처리합니다. 상한이 없으면 지나간 회의의 벡터가
영영 남아 메모리가 회의 수에 비례해 늡니다. 넘으면 오래 넣은 것부터 버립니다 —
한 회의의 후보는 100 남짓이라 진행 중인 회의가 밀려나지 않습니다.
"""


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _unseen(candidates: Sequence[CandidateHead], known: AbstractSet[str]) -> list[str]:
    """아직 없는 내용만, 한 번씩입니다. 같은 말을 하는 후보가 여럿이면 값을 두 번 냅니다."""
    seen = set(known)
    fresh: list[str] = []
    for item in candidates:
        key = _key(item.content)
        if key in seen:
            continue
        seen.add(key)
        fresh.append(item.content)
    return fresh


class VectorCache:
    """내용 해시로 후보 벡터를 재사용합니다. 담는 수에 상한이 있습니다(`MAX_ENTRIES`)."""

    def __init__(
        self,
        source: EmbeddingSource,
        monotonic: Callable[[], float] = time.perf_counter,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self._source = source
        self._max_entries = max_entries
        self._by_hash: OrderedDict[str, tuple[float, ...]] = OrderedDict()
        self._monotonic = monotonic
        self._pending: set[asyncio.Task[None]] = set()
        self._inflight: set[str] = set()
        self.query_ms: list[int] = []
        """질의 임베딩 소요입니다. **cycle 이 기다리는 유일한 임베딩**입니다."""
        self.warm_ms: list[int] = []
        """후보 임베딩 소요입니다. cycle 밖에서 돕니다 — deadline 에 안 실립니다."""

    async def build(self, query: str, candidates: Sequence[CandidateHead]) -> Vectors | None:
        """질의만 기다립니다. 새 후보는 뒤로 던집니다.

        임베딩이 실패하면 `None` 입니다 — 의미 축 없이 두 축으로 돕니다. 검색 한 축이
        빠지는 것과 cycle 전체가 죽는 것 중에는 앞이 낫습니다.
        """
        self._warm(_unseen(candidates, self._by_hash.keys() | self._inflight))
        started = self._monotonic()
        try:
            asked = tuple(await self._source.aembed_query(query))
        except Exception:  # noqa: BLE001 — 축 하나가 빠지는 것이 cycle 실패보다 낫습니다
            self.query_ms.append(round((self._monotonic() - started) * 1000))
            return None
        self.query_ms.append(round((self._monotonic() - started) * 1000))
        return Vectors(
            query=asked,
            candidates={
                item.ordinal: self._by_hash[_key(item.content)]
                for item in candidates
                if _key(item.content) in self._by_hash
            },
        )

    def _warm(self, texts: list[str]) -> None:
        """기다리지 않습니다. 같은 내용을 두 번 던지지 않게 `_inflight` 로 막습니다."""
        if not texts:
            return
        for text in texts:
            self._inflight.add(_key(text))
        task = asyncio.create_task(self._embed(texts))
        # 참조를 안 쥐면 GC 가 도중에 거둬 갑니다.
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _embed(self, texts: list[str]) -> None:
        started = self._monotonic()
        try:
            vectors = await self._source.aembed_documents(texts)
        except Exception:  # noqa: BLE001 — 실패하면 다음 cycle 이 다시 던집니다
            for text in texts:
                self._inflight.discard(_key(text))
            self.warm_ms.append(round((self._monotonic() - started) * 1000))
            return
        # 응답 길이가 요청과 다를 수 있습니다. 짧으면 못 받은 것은 안 담고 다음 cycle 이
        # 다시 던지게 둡니다 — 여기서 터지면 그 해시가 영영 `_inflight` 에 남습니다.
        for text, vector in zip(texts, vectors, strict=False):
            self._store(_key(text), tuple(vector))
        for text in texts:
            self._inflight.discard(_key(text))
        self.warm_ms.append(round((self._monotonic() - started) * 1000))

    def _store(self, key: str, vector: tuple[float, ...]) -> None:
        self._by_hash[key] = vector
        while len(self._by_hash) > self._max_entries:
            self._by_hash.popitem(last=False)

    async def drain(self) -> None:
        """던져둔 것을 마저 기다립니다. 세션이 끝날 때와 테스트에서만 씁니다."""
        while self._pending:
            await asyncio.gather(*tuple(self._pending), return_exceptions=True)
