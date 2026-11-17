"""실험이 재는 자리들을 세웁니다.

**제품 빌더로 세웁니다.** 조립을 따로 짜면 실험이 제품과 다른 경로를 재고, 그 차이는
결과가 갈릴 때까지 안 보입니다. 바깥으로 나가는 것만 갈아끼웁니다 — 서버는 데이터셋을
내주는 transport 로, 색인은 스냅숏으로, 모델은 부르는 쪽이 넘긴 레지스트리로.

DB 도 Valkey 도 열지 않습니다. 저장·재시도·워터마크는 실시간 lane 의 워커가 갖는 일이고
호출 하나를 재는 데는 안 쓰입니다.
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.index import SnapshotShortlistIndex
from benchmarks.live.ledger import LedgerProposal
from benchmarks.server.transport import build_transport
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.server.live_client import HttpLiveClient

__all__ = ["Subjects", "subjects"]

_BASE_URL = "http://server.benchmark"
"""목 transport 가 받으므로 나가지 않습니다. httpx 가 절대 URL 을 요구해서 둡니다."""


@dataclass(frozen=True, slots=True)
class Subjects:
    """실험이 부르는 것들입니다. 자원을 담지 않습니다."""

    live_runs: LiveRuns
    """전사 스냅숏을 읽습니다. 목 서버를 지나므로 wire 파싱이 제품 코드로 돕니다."""

    classifier: ContextClassifier
    shortlist: SnapshotShortlistIndex
    """스냅숏을 색인에 비추는 자리입니다. cycle 마다 부르는 쪽이 `mirror` 를 부릅니다."""


@asynccontextmanager
async def subjects(
    sessions: tuple[TranscriptSession, ...],
    *,
    models: ModelRegistry,
    policies: Policies | None = None,
    proposals: Callable[[Tsid], tuple[LedgerProposal, ...]] | None = None,
) -> AsyncGenerator[Subjects]:
    """데이터셋을 서버 자리에 물리고 자리들을 세웁니다.

    Args:
        models: 모델 클라이언트를 내는 레지스트리입니다. 실험이 카세트를 끼울 자리라
            여기서 만들지 않고 받습니다.
        proposals: 목 서버가 회의마다 스냅숏에 실을 명제입니다. 안 주면 명제 없이 답합니다.
    """
    policy = policies or load_policies()
    prompts = StaticPrompts(policy.prompt_fallbacks)
    shortlist = SnapshotShortlistIndex()
    client = httpx.AsyncClient(
        transport=build_transport(sessions, proposals=proposals), base_url=_BASE_URL
    )
    try:
        yield Subjects(
            live_runs=HttpLiveClient(client, policy.live.max_context_segments),
            classifier=build_live_context_classifier(
                models,
                prompts,
                policy.live.context,
                shortlist,
                window_lines=policy.live.max_context_segments,
                phrases=LivePhrases.from_phrases(policy.phrases),
                retrieval=policy.live.retrieval.model_dump(),
                precision=policy.live.precision_judge,
            ),
            shortlist=shortlist,
        )
    finally:
        await client.aclose()
