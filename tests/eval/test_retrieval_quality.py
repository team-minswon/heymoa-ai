"""의미 검색이 올바른 노트를 찾는가 — 실물 pgvector + 진짜 `OpenAIEmbeddings`.

**여기 말고는 검색 품질을 재는 곳이 없습니다.** `integration/test_embeddings`는 차원만 맞는
가짜 벡터라 멱등성만 보고, `test_chat_quality`는 `_FakeStore`로 pgvector를 우회합니다.
그래서 청킹·임베딩·코사인 검색이 깨져도 지금까지는 전부 초록이었습니다.

돈이 들고 결과가 매번 같지 않습니다. `-m eval` + `OPENAI_API_KEY`가 있어야 돌고,
스키마 fixture가 docker로 pgvector를 띄웁니다.
"""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heymoa_ai.domain.entities.analysis import TranscriptSegment
from heymoa_ai.infrastructure.analysis.embedding import OpenAIEmbedder
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import create_engine, create_session_factory
from heymoa_ai.infrastructure.llm import build_embeddings
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore, SearchHit

DATA: dict[str, Any] = json.loads(
    (Path(__file__).parent / "retrieval_data" / "mixed-workspace.json").read_text(encoding="utf-8")
)

NOTE_IDS: list[str] = [note["noteId"] for note in DATA["notes"]]
"""워크스페이스 경계입니다. `PgEmbeddingStore.search`에 이 목록만 넘깁니다."""

OUTSIDE_IDS: list[str] = [note["noteId"] for note in DATA["outsideNotes"]]
BOUNDARY_QUERY: str = DATA["boundaryQuery"]

HIT_AT_1_MIN = 0.8
"""**측정한 기준선 그대로입니다** (열 질문 중 여덟). 여유를 더 두지 않았습니다.

100%로 못 박지 않는 이유는 두 질문이 지금도 빗나가기 때문이고 — 그게 실제 검색의 한계입니다 —
거기서 더 낮추지 않는 이유는 **한 건이 더 빗나가는 회귀가 조용히 통과하면 안 되기** 때문입니다.
임베딩은 온도가 없어 같은 모델·같은 문장이면 순위가 흔들리지 않습니다. 흔들린다면 그건
모델 스냅샷이 바뀐 것이고, 임계를 낮출 게 아니라 알아야 할 신호입니다.
"""

SEARCH_LIMIT = 20
"""순위 전체를 봅니다 — 빗나갔을 때 "몇 등으로 밀렸나"가 실패 메시지에 필요합니다."""


@dataclass(frozen=True, slots=True)
class _Ranked:
    inside: dict[str, list[str]]
    """질문 → 워크스페이스 **안에서만** 검색한 노트 순위 (중복 청크는 접었습니다)."""

    boundary_all: list[str]
    """경계 질문을 밖 노트까지 열고 검색한 순위. 밖 노트가 실제로 심겼다는 증거입니다."""


def _segments(lines: list[str]) -> tuple[TranscriptSegment, ...]:
    return tuple(
        TranscriptSegment(text=line, start_ms=i * 30_000, end_ms=i * 30_000 + 29_000)
        for i, line in enumerate(lines)
    )


def _notes(ranked: list[SearchHit]) -> list[str]:
    """청크 단위 결과를 노트 순위로 접습니다. 순서는 유지합니다."""
    return list(dict.fromkeys(hit.note_id for hit in ranked))


async def _embed_and_search(settings: Settings) -> _Ranked:
    engine = create_engine(settings)
    try:
        embeddings = build_embeddings(settings)  # 진짜 text-embedding-3-small
        store = PgEmbeddingStore(create_session_factory(engine))
        embedder = OpenAIEmbedder(embeddings, store)
        for note in [*DATA["notes"], *DATA["outsideNotes"]]:
            await embedder.embed(note["noteId"], _segments(note["segments"]))

        inside: dict[str, list[str]] = {}
        boundary_all: list[str] = []
        for query in [*(q["q"] for q in DATA["queries"]), BOUNDARY_QUERY]:
            vector = await embeddings.aembed_query(query)
            inside[query] = _notes(await store.search(NOTE_IDS, vector, limit=SEARCH_LIMIT))
            if query == BOUNDARY_QUERY:
                # 경계 질문만 밖 노트까지 열고 한 번 더 봅니다. 벡터는 방금 것을 다시 씁니다 —
                # 같은 문장을 두 번 임베딩할 이유가 없습니다.
                boundary_all = _notes(
                    await store.search([*NOTE_IDS, *OUTSIDE_IDS], vector, SEARCH_LIMIT)
                )
        return _Ranked(inside=inside, boundary_all=boundary_all)
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def retrieval(schema: str) -> _Ranked:
    """골든 노트를 한 번 심고 질문을 전부 던집니다.

    적재와 검색을 fixture에서 통째로 끝내고 결과만 돌려주는 이유는 **비용**입니다 —
    테스트마다 심으면 임베딩 호출이 배로 듭니다. 세션 스코프 async fixture 대신
    `asyncio.run` 하나를 쓰는 것도 같은 이유입니다. 루프 스코프를 맞출 것이 없습니다.
    """
    settings = Settings(database_url=schema)
    if not settings.openai_api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없다")
    return asyncio.run(_embed_and_search(settings))


def test_질문이_올바른_노트를_top_1로_찾는다(retrieval: _Ranked) -> None:
    """노트들은 주제가 다르되 **어휘가 겹칩니다**(예산·롤백·면접). 단어로 고르면 빗나갑니다."""
    misses = [
        f"  {query['q']}\n    기대 {query['expect']} / 실제 {retrieval.inside[query['q']] or '(없음)'}"
        for query in DATA["queries"]
        if retrieval.inside[query["q"]][:1] != [query["expect"]]
    ]
    hit_at_1 = 1 - len(misses) / len(DATA["queries"])

    assert hit_at_1 >= HIT_AT_1_MIN, (
        f"hit@1 {hit_at_1:.2f} < {HIT_AT_1_MIN} — 빗나간 질문:\n" + "\n".join(misses)
    )


def test_워크스페이스_밖_노트는_검색에_안_섞인다(retrieval: _Ranked) -> None:
    """`note_ids` 필터가 빠지면 남의 노트가 답에 들어갑니다.

    밖 노트는 안쪽 배포 노트와 거의 같은 주제라, 경계가 없으면 이 질문의 top-1을 **뺏습니다**.
    앞 단언이 그 사실을 확인합니다 — 밖 노트가 안 심겼다면 뒤 단언은 공허하게 통과합니다.

    **여기가 보는 것은 스토어까지입니다.** 그 앞의 배선(`transcripts.search` → `workspace_notes`
    → `note_ids`)은 `integration/test_chat_tools_loop.py`의 `test_다른_워크스페이스_전사는_안_잡힌다`가
    실제 도구를 태워서 봅니다. 경계는 벡터와 무관해서 거기선 가짜 임베딩으로 충분하고,
    과금되는 이 자리에서 같은 것을 반복하지 않습니다.
    """
    # `OUTSIDE_IDS[0]`입니다 — 데이터에서 밖 노트를 지우면 슬라이스 비교는 공허하게 통과합니다.
    assert retrieval.boundary_all[:1] == [OUTSIDE_IDS[0]], (
        f"경계를 열면 밖 노트가 top-1이어야 합니다. 실제 순위: {retrieval.boundary_all}"
    )
    assert not set(retrieval.inside[BOUNDARY_QUERY]) & set(OUTSIDE_IDS), (
        f"워크스페이스 밖 노트가 검색 결과에 들어왔습니다: {retrieval.inside[BOUNDARY_QUERY]}"
    )
