"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`OPENAI_API_KEY`가 없으면 통째로 건너뜁니다. `-m 'not eval'`이 기본이라 명시해야만 돕니다.
"""

from collections.abc import Awaitable, Callable, Iterator

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.llm import build_chat_model

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]


@pytest.fixture(scope="session")
def analyzer() -> Iterator[LangGraphAnalyzer]:
    # 환경변수만 보면 `.env`에만 키를 넣은 사람은 이유도 모른 채 건너뛰게 됩니다.
    settings = Settings()
    if not settings.openai_api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없다")
    yield LangGraphAnalyzer(build_chat_model(settings))


@pytest.fixture(scope="session")
def analyze(analyzer: LangGraphAnalyzer) -> Analyze:
    """전사 하나당 한 번만 호출합니다. 케이스마다 부르면 비용이 배로 듭니다."""
    cache: dict[int, AnalysisResult] = {}

    async def run(transcript: Transcript) -> AnalysisResult:
        key = id(transcript)
        if key not in cache:
            cache[key] = await analyzer.analyze(transcript, run_key=f"eval-{id(transcript)}")
        return cache[key]

    return run
