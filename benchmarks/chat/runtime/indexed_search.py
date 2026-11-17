"""채팅 실험의 실물 전사 색인입니다. 검색이 판정 대상인 실험(`needs_index`)이 대역 대신 씁니다.

**색인과 검색은 운영 코드 그대로입니다.** 자르기·임베딩·적재는 `TranscriptIndexingService` 와
`TranscriptIndexDao`, 검색은 운영 `build_search` 와 같은 조립을 운영 정책(`TRANSCRIPT_SEARCH`)으로 한 것입니다. 여기서 하는 일은 케이스의
말을 전사로 옮기고, 회의록 id 를 케이스끼리 겹치지 않게 바꾸는 것뿐입니다.

**회의록 id 를 내용으로 바꿔 넣습니다.** 케이스마다 같은 id(`EVAL_NOTE_ID`)에 다른 본문을 싣습니다. 그대로
넣으면 앞 케이스의 전사가 뒤 케이스에서 검색됩니다. 내용·임베딩 모델·자르기 크기에서 만든 id 라, 같은
회의록은 케이스와 회차를 건너 한 번만 임베딩합니다 — 이것이 색인 캐시입니다.
"""

import asyncio
import hashlib
import json
import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from tsidpy import TSID

from benchmarks.chat.cases import ChatCase
from benchmarks.chat.runtime.search import case_passages
from heymoa.application.interfaces.search.proposal_search import ProposalReader
from heymoa.application.interfaces.search.transcript_search import (
    RetrievedHitDto,
    TranscriptIndexer,
    TranscriptReader,
)
from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy
from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegmentVo
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    FusedTranscriptReader,
    ProposalSearchDao,
    TranscriptIndexDao,
    TranscriptTrigramDao,
    TranscriptVectorDao,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.policies.retrieval import TRANSCRIPT_SEARCH

__all__ = [
    "INDEXED_SEARCH",
    "CaseIndex",
    "IndexShape",
    "index_fingerprint",
    "open_case_index",
    "search_label",
    "stored_note_ids",
]

INDEXED_SEARCH = "real-index-v1"
"""manifest 의 `search_double` 에 남기는 실물 색인 방식입니다. 색인에 넣는 법을 바꾸면 이름도 바꿉니다."""

_REPO = Path(__file__).resolve().parents[3]
"""`alembic.ini` 가 있는 자리입니다."""

IsIndexed = Callable[[str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class IndexShape:
    """색인 행을 가르는 값입니다. 하나라도 바뀌면 같은 본문도 다른 색인입니다."""

    embedding_model: str
    max_chunk_size: int
    line_interval_ms: int

    @classmethod
    def of(cls, policies: Policies, line_interval_ms: int) -> "IndexShape":
        return cls(
            policies.gateway.embedding.model, policies.indexing.max_chunk_size, line_interval_ms
        )


def search_label(policy: TranscriptSearchPolicy = TRANSCRIPT_SEARCH) -> str:
    """manifest 에 남길 검색 방식입니다. 운영 정책의 레인이 바뀌면 이름도 따라 바뀝니다."""
    return f"{INDEXED_SEARCH}:{'+'.join(lane.value.lower() for lane in policy.lanes)}"


def stored_note_ids(case: ChatCase, shape: IndexShape) -> dict[str, str]:
    """케이스의 회의록 id → 색인에 넣는 id 입니다."""
    return {
        note_id: _stored_id(note_id, hits, shape) for note_id, hits in _notes(case, shape).items()
    }


def index_fingerprint(cases: Iterable[ChatCase], shape: IndexShape) -> str:
    """실험이 읽는 색인의 지문입니다. 케이스 순서와 무관합니다."""
    stored = sorted({each for case in cases for each in stored_note_ids(case, shape).values()})
    return hashlib.sha256(json.dumps(stored).encode()).hexdigest()


# 색인 id 표를 넣는 쪽(`CaseIndex`)과 되돌리는 쪽(`_CaseSearch`)이 같이 바뀌어 한 파일에 둡니다.
class CaseIndex:
    """케이스 하나의 회의록을 색인에 넣고, 그 케이스만 보는 검색을 줍니다."""

    def __init__(
        self,
        indexer: TranscriptIndexer,
        search: TranscriptReader,
        shape: IndexShape,
        is_indexed: IsIndexed,
        proposals: ProposalReader | None = None,
    ) -> None:
        """`proposals` 는 운영과 같은 명제 검색입니다. 케이스 명제를 넣지 않으므로 비어 있으면 0건입니다."""
        self._indexer = indexer
        self._search = search
        self._shape = shape
        self._is_indexed = is_indexed
        self.proposals = proposals

    async def search_for(self, case: ChatCase) -> TranscriptReader:
        """이미 들어 있는 회의록은 건너뜁니다. 녹음 모드에서 다시 넣으면 그때마다 임베딩을 삽니다."""
        stored: dict[str, str] = {}
        for note_id, hits in _notes(case, self._shape).items():
            key = _stored_id(note_id, hits, self._shape)
            if not await self._is_indexed(key):
                await self._indexer.index_transcript(key, _transcript(hits, self._shape))
            stored[note_id] = key
        return _CaseSearch(self._search, stored)


@asynccontextmanager
async def open_case_index(
    database_url: str, embeddings: Embeddings, policies: Policies, line_interval_ms: int
) -> AsyncIterator[CaseIndex]:
    """전용 DB 에 스키마를 올리고 운영 조립 그대로의 색인·검색을 엽니다.

    Raises:
        RuntimeError: 마이그레이션이 실패했습니다.
    """
    await _migrate(database_url)
    database = TransactionRunner(create_engine(database_url), OtelTransactionMetrics())
    try:
        shape = IndexShape.of(policies, line_interval_ms)
        indexer = TranscriptIndexingService(
            TranscriptIndexDao(database, embeddings),
            TiktokenMeasure(shape.embedding_model),
            shape.max_chunk_size,
        )
        search = _build_search(database, embeddings, TRANSCRIPT_SEARCH)
        # 운영 `build_proposal_search` 와 같은 조립입니다.
        proposals = ProposalSearchDao(database, embeddings, TRANSCRIPT_SEARCH.trigram_threshold)
        yield CaseIndex(indexer, search, shape, _rows_in(database), proposals)
    finally:
        database.engine.dispose()


class _CaseSearch(TranscriptReader):
    """케이스의 회의록 id 를 색인 id 로 바꿔 묻고, 결과를 케이스의 id 로 되돌립니다."""

    def __init__(self, inner: TranscriptReader, stored: dict[str, str]) -> None:
        self._inner = inner
        self._stored = stored
        self._original = {key: note_id for note_id, key in stored.items()}

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        # 케이스에 없는 회의록은 색인에도 없습니다. 빼고 물어야 남의 케이스 행에 안 닿습니다.
        keys = tuple(self._stored[note] for note in scope.note_ids if note in self._stored)
        if not keys:
            return []
        found = await self._inner.find_similar(replace(scope, note_ids=keys), query, limit)
        return [
            replace(each, hit=replace(each.hit, note_id=self._original[each.hit.note_id]))
            for each in found
        ]

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        keys = [self._stored[note] for note in note_ids if note in self._stored]
        indexed = await self._inner.find_indexed_notes(keys) if keys else frozenset()
        return frozenset(self._original[key] for key in indexed)


def _notes(case: ChatCase, shape: IndexShape) -> dict[str, tuple[SearchHitVo, ...]]:
    """케이스의 말을 회의록마다 모읍니다. 같은 회의록의 같은 줄은 한 번만 둡니다."""
    grouped: dict[str, dict[SearchHitVo, None]] = {}
    for hit in case_passages(case, shape.line_interval_ms):
        grouped.setdefault(hit.note_id, {})[hit] = None
    return {note_id: tuple(hits) for note_id, hits in grouped.items()}


def _stored_id(note_id: str, hits: tuple[SearchHitVo, ...], shape: IndexShape) -> str:
    """회의록 id 칸(13자)에 맞는 TSID 문자열입니다. 64비트 해시라 데이터셋 안에서 겹칠 일은 없습니다."""
    payload = json.dumps(
        [
            note_id,
            [(hit.text, hit.start_ms) for hit in hits],
            shape.embedding_model,
            shape.max_chunk_size,
        ],
        ensure_ascii=False,
    )
    number = int.from_bytes(hashlib.sha256(payload.encode()).digest()[:8]) >> 1
    return str(TSID(number))


def _transcript(hits: tuple[SearchHitVo, ...], shape: IndexShape) -> Transcript:
    """말 하나를 발화 하나로 둡니다. 발화 길이는 줄 간격입니다."""
    return Transcript(
        tuple(
            TranscriptSegmentVo(
                TSID(at + 1), hit.text, hit.start_ms, hit.start_ms + shape.line_interval_ms
            )
            for at, hit in enumerate(hits)
        )
    )


def _build_search(
    database: TransactionRunner,
    embeddings: Embeddings,
    policy: TranscriptSearchPolicy,
) -> TranscriptReader:
    """운영 `build_search`(`infrastructure/runtime/adapters.py`)와 같은 조립입니다.

    벤치마크는 프롬프트 원천을 고르는 제품 조립(`container`)을 가져가지 않아 여기 한 벌 둡니다. 저쪽을 바꾸면
    여기도 바꿉니다.
    """
    lanes: list[TranscriptReader] = [
        TranscriptVectorDao(database, embeddings)
        if channel is RetrievalChannel.VECTOR
        else TranscriptTrigramDao(database, policy.trigram_threshold)
        for channel in policy.lanes
    ]
    return lanes[0] if len(lanes) == 1 else FusedTranscriptReader(lanes, policy.rrf_k)


def _rows_in(database: TransactionRunner) -> IsIndexed:
    """단위가 하나라도 있는 회의인가입니다. 트라이그램 레인의 판정과 같습니다."""
    lane = TranscriptTrigramDao(database, TRANSCRIPT_SEARCH.trigram_threshold)

    async def is_indexed(note_id: str) -> bool:
        return note_id in await lane.find_indexed_notes([note_id])

    return is_indexed


async def _migrate(database_url: str) -> None:
    """운영과 같은 마이그레이션으로 스키마를 올립니다. 이미 올라가 있으면 아무것도 안 합니다."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        "upgrade",
        "head",
        cwd=_REPO,
        env={**os.environ, "DATABASE_URL": database_url},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, error = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(f"색인 DB 마이그레이션이 실패했습니다: {error.decode()[-500:]}")
