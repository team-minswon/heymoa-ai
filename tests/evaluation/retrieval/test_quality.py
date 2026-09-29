"""의미 검색이 올바른 노트를 찾는가 — 실물 pgvector + 진짜 `OpenAIEmbeddings`.

**여기 말고는 검색 품질을 재는 곳이 없습니다.** `integration/test_embeddings`는 차원만 맞는
가짜 벡터라 멱등성만 보고, `chatbot/test_quality`는 `_FakeSearch`로 pgvector를 우회합니다.
그래서 청킹·임베딩·코사인 검색이 깨져도 지금까지는 전부 초록이었습니다.

돈이 들고 결과가 매번 같지 않습니다. `-m eval` + `LLM_API_KEY`가 있어야 돌고,
스키마 fixture가 docker로 pgvector를 띄웁니다.
"""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.search import (
    PgTranscriptIndex,
    PgVectorSearch,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.execution import require_api_key
from tests.factories.policies import BUDGET, POOL

CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "cases" / "mixed-workspace.json").read_text(encoding="utf-8")
)

NOTE_IDS: list[str] = [note["noteId"] for note in CASES["notes"]]
"""워크스페이스 경계입니다. `PgVectorSearch.search`에 이 목록만 넘깁니다."""

OUTSIDE_IDS: list[str] = [note["noteId"] for note in CASES["outsideNotes"]]
BOUNDARY_QUERY: str = CASES["boundaryQuery"]

BASELINE_HITS: list[dict[str, str]] = [q for q in CASES["queries"] if q["baseline"] == "hit"]
"""**측정해서 맞았던 질문들입니다. 하나라도 빗나가면 회귀입니다.**

비율(hit@1) 하한을 안 쓰는 이유는 **상쇄** 때문입니다 — 총합만 보면 맞던 질문이 깨지고
빗나가던 질문이 고쳐졌을 때 같은 8/10이라 통과합니다. 질문별로 봐야 회귀가 걸립니다.

100%를 요구하지 않는 이유는 `baseline: "miss"` 둘이 지금도 빗나가기 때문입니다 — 그게 실제
검색의 한계이고, 질문을 쉽게 고치면 골든셋이 그때부터 아무것도 안 잽니다. 그것들이 맞게 되면
데이터의 `baseline`을 `hit`으로 올려서 기준선을 조입니다.

임베딩은 온도가 없어 같은 모델·같은 문장이면 순위가 흔들리지 않습니다. 흔들린다면 모델
스냅샷이 바뀐 것이고, 기준선을 낮출 게 아니라 알아야 할 신호입니다.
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
        TranscriptSegment(
            segment_id=parse_tsid(f"01JSEG{i:07d}"),
            text=line,
            start_ms=i * 30_000,
            end_ms=i * 30_000 + 29_000,
        )
        for i, line in enumerate(lines)
    )


def _scope(note_ids: list[str]) -> NoteScope:
    """검색 범위입니다. 목록 밖 노트는 결과에 못 나옵니다."""
    return NoteScope(workspace_id="0WSEVAL000001", note_ids=tuple(note_ids))


def _notes(ranked: list[RetrievedHit]) -> list[str]:
    """청크 단위 결과를 노트 순위로 접습니다. 순서는 유지합니다."""
    return list(dict.fromkeys(found.hit.note_id for found in ranked))


async def _embed_and_search(database_url: str) -> _Ranked:
    settings = Settings.from_env()
    engine = create_engine(database_url, POOL, BUDGET)
    try:
        # 진짜 text-embedding-3-small입니다. 여기 말고는 검색 품질을 재는 곳이 없습니다.
        gateway = load_policies().gateway
        embedding = gateway.embedding
        embeddings = build_embeddings(
            embedding,
            settings.llm.api_key.get_secret_value(),
            settings.llm.base_url,
            gateway.allowed_providers,
        )
        sessions = create_session_factory(engine)
        search = PgVectorSearch(sessions, embeddings)
        index = TranscriptIndexingService(
            PgTranscriptIndex(sessions, embeddings),
            TiktokenMeasure(embedding.model),
            load_policies().indexing.max_chunk_size,
        )
        for note in [*CASES["notes"], *CASES["outsideNotes"]]:
            await index.index_transcript(
                note["noteId"], Transcript(segments=_segments(note["segments"]))
            )

        inside: dict[str, list[str]] = {}
        boundary_all: list[str] = []
        for query in [*(q["q"] for q in CASES["queries"]), BOUNDARY_QUERY]:
            inside[query] = _notes(await search.find_similar(_scope(NOTE_IDS), query, SEARCH_LIMIT))
            if query == BOUNDARY_QUERY:
                # 경계 질문만 밖 노트까지 열고 한 번 더 봅니다. 벡터는 방금 것을 다시 씁니다 —
                # 같은 문장을 두 번 임베딩할 이유가 없습니다.
                boundary_all = _notes(
                    await search.find_similar(
                        _scope([*NOTE_IDS, *OUTSIDE_IDS]), query, SEARCH_LIMIT
                    )
                )
        return _Ranked(inside=inside, boundary_all=boundary_all)
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def retrieval(request: pytest.FixtureRequest) -> _Ranked:
    """골든 노트를 한 번 심고 질문을 전부 던집니다.

    적재와 검색을 fixture에서 통째로 끝내고 결과만 돌려주는 이유는 **비용**입니다 —
    테스트마다 심으면 임베딩 호출이 배로 듭니다. 세션 스코프 async fixture 대신
    `asyncio.run` 하나를 쓰는 것도 같은 이유입니다. 루프 스코프를 맞출 것이 없습니다.

    **`schema`를 인자로 안 받고 여기서 당겨 씁니다.** 인자로 받으면 pytest가 키 검사보다
    먼저 컨테이너를 띄우고 마이그레이션을 돌려서, 키도 docker도 없는 환경이 건너뛰는 대신
    실패합니다. 키가 있을 때만 DB를 세웁니다.
    """
    require_api_key(Settings.from_env().llm.api_key.get_secret_value())
    schema: str = request.getfixturevalue("schema")
    return asyncio.run(_embed_and_search(schema))


def test_기준선에서_맞던_질문은_계속_top_1이다(retrieval: _Ranked) -> None:
    """노트들은 주제가 다르되 **어휘가 겹칩니다**(예산·롤백·면접). 단어로 고르면 빗나갑니다.

    질문 중 셋은 정답 노트의 표면 어휘를 아예 안 쓰고 **오답 노트의 어휘**를 씁니다 —
    "가입자가 내는 월 부담"의 답은 요금제 노트인데 '부담'은 채용 노트에만, '가입'은 캠페인
    노트에만 있습니다. 어휘 일치로 푸는 검색은 여기서 걸립니다.
    """
    regressed = [
        f"  {query['q']}\n    기대 {query['expect']} / 실제 {retrieval.inside[query['q']] or '(없음)'}"
        for query in BASELINE_HITS
        if retrieval.inside[query["q"]][:1] != [query["expect"]]
    ]

    assert not regressed, (
        f"기준선({len(BASELINE_HITS)}/{len(CASES['queries'])})에서 맞던 질문이 "
        f"{len(regressed)}건 빗나갔습니다:\n" + "\n".join(regressed)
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
